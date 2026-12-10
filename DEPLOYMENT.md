# Copper Craft — Production Deployment & Operations Checklist

> **Important:** Complete and verify every check below on your target server before directing live customer traffic to the application.

## 1. Environment Variables & Secrets

Create `.env` (or inject via your hosting secret manager; never commit `.env` to Git):

```env
DJANGO_SETTINGS_MODULE=config.settings.prod
DJANGO_SECRET_KEY=<50+-character cryptographically random secret>
DJANGO_DEBUG=False
DJANGO_ALLOWED_HOSTS=yourdomain.com,www.yourdomain.com
CSRF_TRUSTED_ORIGINS=https://yourdomain.com,https://www.yourdomain.com

SQLITE_DB_PATH=db.sqlite3

FIREBASE_API_KEY=<firebase-web-api-key>
FIREBASE_AUTH_DOMAIN=<your-project>.firebaseapp.com
FIREBASE_PROJECT_ID=<your-project-id>
FIREBASE_SERVICE_ACCOUNT_KEY_PATH=/secure/path/to/firebase-service-account.json

EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.yourprovider.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=<smtp-user>
EMAIL_HOST_PASSWORD=<smtp-password>
DEFAULT_FROM_EMAIL=no-reply@yourdomain.com

SECURE_SSL_REDIRECT=True
SESSION_COOKIE_SECURE=True
CSRF_COOKIE_SECURE=True
SECURE_HSTS_SECONDS=31536000

RAZORPAY_KEY_ID=rzp_live_...
RAZORPAY_KEY_SECRET=<live-razorpay-key-secret>
RAZORPAY_WEBHOOK_SECRET=<live-razorpay-webhook-secret>
RAZORPAY_CURRENCY=INR
```

## 2. Dependency Pinning & Updates

1. Inspect [requirements.txt](requirements.txt) and lock exact tested versions after `pip install -r requirements.txt`:
   ```powershell
   pip freeze > requirements.lock.txt
   ```
2. Check for known security vulnerabilities regularly using `pip-audit` or GitHub Dependabot before upgrading dependencies.

## 3. Database Setup (SQLite), Migrations & Admin Creation

1. Keep `SQLITE_DB_PATH` stored on persistent disk with restricted file permissions (and back it up daily).
2. Run migrations and verify Django deployment checks:
   ```powershell
   $env:DJANGO_SETTINGS_MODULE="config.settings.prod"
   python manage.py check --deploy
   python manage.py makemigrations --check --dry-run
   python manage.py migrate
   ```
3. Create the initial superuser account:
   ```powershell
   python manage.py createsuperuser
   ```
4. Configure initial `SiteSettings`, `ShippingSettings`, `NavigationLink`, `ProductCategory`, and `Product` records through `/admin/` or `/dashboard/` (never run sample dev seeders in production).

## 4. Static Files & Media Storage

1. Collect static files for WhiteNoise (`CompressedManifestStaticFilesStorage`):
   ```powershell
   python manage.py collectstatic --noinput
   ```
2. Configure your web server (Nginx / IIS / Reverse Proxy) or object storage to serve `MEDIA_ROOT` (`media/`) at `/media/` with script execution disabled inside the upload directory (`X-Content-Type-Options: nosniff`).

## 5. HTTPS, Domain & Razorpay Webhooks

1. Terminate TLS (HTTPS) at your reverse proxy or load balancer and forward `X-Forwarded-Proto: https` (handled by `SECURE_PROXY_SSL_HEADER` in `config/settings/prod.py`).
2. Verify `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` match your exact production domain(s).
3. In the Razorpay Live Dashboard, register webhook endpoint `https://yourdomain.com/payments/webhook/razorpay/` for `payment.captured`, `order.paid`, and `payment.failed`, and store the webhook secret in `RAZORPAY_WEBHOOK_SECRET`.

## 6. Error Logging & Monitoring

- Production logs rotate automatically at `logs/copper_craft.log` (5 MB × 5 backups) via `RotatingFileHandler` in `config/settings/prod.py`.
- Never log passwords, session cookies, `RAZORPAY_KEY_SECRET`, or raw card/CVV fields.
- Configure external uptime health checks against `/` and alert on HTTP `5xx` responses.

## 7. Automated Backups & Recovery Plan

1. Schedule [scripts/backup_copper_craft.ps1](scripts/backup_copper_craft.ps1) daily via Windows Task Scheduler:
   ```powershell
   powershell.exe -ExecutionPolicy Bypass -File "C:\path\to\e-commerce\scripts\backup_copper_craft.ps1" -BackupDir "D:\Backups\CopperCraft" -RetainDays 14
   ```
2. Copy backups off-host to encrypted cloud/object storage.
3. **Recovery test procedure** (run periodically on a staging copy):
   ```powershell
   Copy-Item -Path D:\Backups\CopperCraft\copper_craft_YYYYMMDD_HHMMSS.sqlite3 -Destination .\db_staging.sqlite3 -Force
   Expand-Archive -Path D:\Backups\CopperCraft\media_YYYYMMDD_HHMMSS.zip -DestinationPath .\media -Force
   ```

## 8. Pre-Launch Verification Commands

Run the full test suite and deployment check before going live:

```powershell
python manage.py test
$env:DJANGO_SETTINGS_MODULE="config.settings.prod"
python manage.py check --deploy
```
