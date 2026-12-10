#!/usr/bin/env python3
"""Read-only ICP+ appointment availability monitor for Zaragoza.

It navigates only the public ICP+ flow, fills applicant details from environment
secrets, and reports a possible appointment page. It never solves CAPTCHA,
chooses a date, or confirms/books an appointment.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import smtplib
import sys
import time
import unicodedata
from email.message import EmailMessage
from pathlib import Path

from selenium import webdriver
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait

BASE_URL = "https://icp.administracionelectronica.gob.es/icpplus/citar?p=50&locale=es"
OFFICIAL_URL = "https://icp.administracionelectronica.gob.es/icpplus/acOpcDirect"
PROCEDURE_VALUE = "4010"  # POLICÍA - TOMA DE HUELLAS
STATE_FILE = Path("state.json")
LOG = logging.getLogger("zaragoza-monitor")

NO_APPOINTMENT_PHRASES = (
    "no hay citas disponibles",
    "en este momento no hay citas disponibles",
    "no existen citas disponibles",
    "agotadas las citas",
    "no hay citas disponibles para la reserva sin cl@ve",
)

def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    return "".join(ch for ch in value if not unicodedata.combining(ch)).casefold().strip()

def send_email(subject: str, body: str) -> None:
    username = os.environ["MAIL_USERNAME"].strip()
    app_password = os.environ["MAIL_APP_PASSWORD"].replace(" ", "").strip()
    recipient = os.environ["NOTIFY_EMAIL"].strip()

    msg = EmailMessage()
    msg["From"] = username
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(username, app_password)
        smtp.send_message(msg)
    LOG.info("Email notification sent.")

def load_state() -> str:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return str(data.get("status", "unknown"))
    except (OSError, ValueError, TypeError):
        return "unknown"

def save_state(status: str) -> None:
    STATE_FILE.write_text(
        json.dumps({"status": status}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

def make_driver() -> webdriver.Chrome:
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--window-size=1365,900")
    options.add_argument("--lang=es-ES")
    # No stealth plugins, proxy rotation, CAPTCHA services, or access-control bypass.
    return webdriver.Chrome(options=options)

def choose_nationality(select_element, label: str) -> None:
    select = Select(select_element)
    wanted = normalize(label)
    options = [(opt.text.strip(), normalize(opt.text)) for opt in select.options]
    exact = [text for text, norm in options if norm == wanted]
    matches = exact or [text for text, norm in options if wanted and wanted in norm]
    if len(matches) != 1:
        raise RuntimeError(
            "NATIONALITY_LABEL did not match exactly one country option. "
            "Check the country name as displayed in the ICP+ dropdown."
        )
    select.select_by_visible_text(matches[0])

def inspect_appointment_page(driver) -> tuple[str, str]:
    body = driver.find_element(By.TAG_NAME, "body").text
    normalized_body = normalize(body)

    if any(normalize(phrase) in normalized_body for phrase in NO_APPOINTMENT_PHRASES):
        return "none", "ICP+ reports that no appointments are currently available."

    # The ICP+ flow commonly displays a CAPTCHA/date/office selection stage only
    # after the request reaches an appointment-selection page. CAPTCHA is left
    # for the user; its presence is not bypassed.
    ids = {el.get_attribute("id") for el in driver.find_elements(By.CSS_SELECTOR, "input, select, iframe")}
    date_words = ("fecha", "hora", "selecciona una cita", "seleccione una cita")
    has_date_text = any(word in normalized_body for word in date_words)
    has_calendar_control = bool({"idCaptcha", "idSede"} & ids)

    if has_calendar_control or has_date_text:
        return "available", (
            "The ICP+ flow reached a date/appointment-selection or CAPTCHA stage. "
            "This is a possible available slot, not a confirmed booking. Open the official site "
            "immediately and complete any CAPTCHA/SMS steps yourself."
        )

    # Do not interpret an unfamiliar page, block page, or changed form as availability.
    title = (driver.title or "").strip()
    raise RuntimeError(
        f"Unrecognized ICP+ response (page title: {title or 'unknown'}). "
        "No availability alert was sent; inspect the GitHub Actions log."
    )

def check_once() -> tuple[str, str]:
    required = ("NIE_NUMBER", "FULL_NAME", "NATIONALITY_LABEL")
    missing = [key for key in required if not os.environ.get(key, "").strip()]
    if missing:
        raise RuntimeError("Missing GitHub Secrets: " + ", ".join(missing))

    driver = make_driver()
    try:
        wait = WebDriverWait(driver, 25)
        LOG.info("Opening official ICP+ Zaragoza flow.")
        driver.get(BASE_URL)

        # Zaragoza uses the general ICP+ route; the procedure selector is [1].
        tramite = wait.until(
            EC.presence_of_element_located((By.ID, "tramiteGrupo[1]"))
        )
        Select(tramite).select_by_value(PROCEDURE_VALUE)
        wait.until(EC.element_to_be_clickable((By.ID, "btnAceptar"))).click()

        # Non-Cl@ve route. Any CAPTCHA or access-control screen is not bypassed.
        wait.until(EC.element_to_be_clickable((By.ID, "btnEntrar"))).click()

        nie = wait.until(EC.presence_of_element_located((By.ID, "txtIdCitado")))
        name = driver.find_element(By.ID, "txtDesCitado")
        country = driver.find_element(By.ID, "txtPaisNac")
        nie.clear()
        nie.send_keys(os.environ["NIE_NUMBER"].strip())
        name.clear()
        name.send_keys(os.environ["FULL_NAME"].strip())
        choose_nationality(country, os.environ["NATIONALITY_LABEL"])

        wait.until(EC.element_to_be_clickable((By.ID, "btnEnviar"))).click()
        time.sleep(2)

        # Some ICP+ variants show an intermediate "Solicitar cita" step.
        # Only click the standard continuation button; never click date/time
        # options or any final confirmation/booking control.
        body_norm = normalize(driver.find_element(By.TAG_NAME, "body").text)
        if "solicitar cita" in body_norm:
            candidates = driver.find_elements(By.ID, "btnEnviar")
            if candidates and candidates[0].is_displayed() and candidates[0].is_enabled():
                candidates[0].click()
                time.sleep(3)

        return inspect_appointment_page(driver)
    except TimeoutException as exc:
        raise RuntimeError(
            "ICP+ page timed out or its form changed. No availability alert was sent."
        ) from exc
    except WebDriverException as exc:
        raise RuntimeError(
            "Browser/network error while checking ICP+. No availability alert was sent."
        ) from exc
    finally:
        driver.quit()

def test_email() -> None:
    send_email(
        "[测试] Zaragoza 指纹预约监控邮件正常",
        "这是一封测试邮件。若你收到此邮件，Gmail SMTP 配置成功。\n\n"
        f"官方预约入口：{OFFICIAL_URL}\n",
    )

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test-email", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )

    if args.test_email:
        test_email()
        return 0

    previous = load_state()
    status, detail = check_once()
    LOG.info("Check result: %s", status)

    if status == "available" and previous != "available":
        send_email(
            "【预约提醒】Zaragoza 可能出现指纹预约名额",
            "ICP+ 预约流程似乎已进入日期/预约选择页面。\n\n"
            "这只是可预约的可能信号，请立即打开官方页面核实；名额可能很快消失。\n"
            "程序不会处理验证码、短信验证码，也不会替你选择日期或提交预约。\n\n"
            f"检测说明：{detail}\n\n官方预约入口：{OFFICIAL_URL}\n",
        )
    elif status == "none":
        LOG.info("No appointment available.")
    else:
        LOG.info("Availability was already detected in the previous run; duplicate email suppressed.")

    save_state(status)
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        LOG.exception("Monitor failed: %s", exc)
        raise SystemExit(1)
