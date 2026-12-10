# Zaragoza ICP+ appointment monitor

A cautious, read-only monitor for the official Spanish ICP+ portal:
- Province: Zaragoza (`p=50`)
- Procedure: `4010` — POLICÍA-TOMA DE HUELLAS
- Schedule: every 15 minutes via GitHub Actions
- Notification: Gmail SMTP

It does **not** solve CAPTCHA, bypass access controls, choose an appointment time, or confirm/book an appointment. A date/CAPTCHA stage is treated as a *possible* availability signal; always verify manually.

## 1. Create a repository

Create a new **public** repository on GitHub (for example `zaragoza-cita-monitor`) and upload all files from this folder, including `.github/workflows/monitor.yml`.

Why public? GitHub Free includes standard GitHub-hosted runner minutes for public repositories. A private repository may consume the limited monthly minutes quota. Do not put personal details in the source files; use repository Secrets below.

## 2. Create Gmail App Password

1. Enable 2-Step Verification on the Google Account.
2. Open Google Account → Security → App passwords.
3. Create an app password for this monitor and copy the generated 16-character value.
4. Never use your normal Gmail password.

Google may not show App passwords for some managed or protected accounts.

## 3. Add GitHub Actions Secrets

Repository → Settings → Secrets and variables → Actions → New repository secret.

Add these six secrets:

| Secret name | Value |
|---|---|
| `MAIL_USERNAME` | Your Gmail address used to send the alert |
| `MAIL_APP_PASSWORD` | The 16-character Gmail App Password |
| `NOTIFY_EMAIL` | Email address where you want alerts (can be same Gmail) |
| `NIE_NUMBER` | Your NIE or passport number exactly as required by ICP+ |
| `FULL_NAME` | Full name as it appears in your identity document |
| `NATIONALITY_LABEL` | Country name exactly as displayed in the ICP+ nationality dropdown |

Do not paste any of these values into chat, source code, README, or GitHub Issues.

## 4. Test email

Open the repository's **Actions** tab → `Zaragoza appointment monitor` → `Run workflow`.
Tick `Send a Gmail test message instead of checking ICP+` and run it.
Confirm the test email arrives.

## 5. Start monitoring

The scheduled workflow runs automatically at minutes 7, 22, 37, and 52 of each hour (UTC). GitHub may delay scheduled jobs during high load. The first run may need to be started manually from Actions.

The workflow updates `state.json` to avoid sending repeated alerts every 15 minutes while a possible appointment page remains visible. When the portal returns to “no appointments”, the state resets and a later new availability can trigger another email.

## 6. Important limitations

- ICP+ can change its pages and form controls; if the monitor reports an unknown page or timeout, it stops and does not send a false availability alert.
- This version follows the non-Cl@ve route. If the appointment flow requires Cl@ve or a CAPTCHA earlier than expected, it will stop rather than bypass it.
- A detected calendar/CAPTCHA page is only a possible slot. The appointment may disappear before you open the official site.
- Keep the repository public only if you are comfortable with the source code being visible. Secrets are not included in the repository, but public repository Actions workflows should still be reviewed before enabling.
- Use only for your own appointment and keep the interval at 15 minutes; do not run multiple copies or attempt to evade rate limits.

Official appointment portal:
https://icp.administracionelectronica.gob.es/icpplus/acOpcDirect
