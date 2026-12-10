# Copper Craft — Django, SQLite & Firebase E-Commerce Platform

Copper Craft is a modular Django e-commerce platform built for selling handcrafted pure copper water pots, bottles, jugs, glasses, utensils, and related drinkware/kitchenware.

## Project Structure

- `config/` — Django project configuration (`settings/base.py`, `settings/dev.py`, `settings/prod.py`, root `urls.py`, `asgi.py`, `wsgi.py`).
- `apps/core/` — Shared abstract models (`TimeStampedModel`), database-driven site configuration (`SiteSettings`, `NavigationLink`, `HeroBanner`, `ValueProposition`, `ContactInquiry`), context processor, home/about/contact views, custom error handlers, and `seed_copper_craft` command.
- `apps/accounts/` — Custom user model (`accounts.User`), shipping address book (`UserAddress`), authentication, and profile views/forms.
- `apps/products/` — Hierarchical `Category`, `Product`, `ProductImage`, and `ProductSpecification` catalog models and views.
- `apps/inventory/` — `StockItem` (1:1 with `Product`) and `StockMovement` audit ledger.
- `apps/cart/` — Session and user-backed `Cart` and `CartItem` models and cart views.
- `apps/orders/` — `Order`, `OrderItem`, and `OrderStatusHistory` models and order views.
- `apps/payments/` — `PaymentTransaction` and `RefundRecord` models and payment status views.
- `apps/reviews/` — Verified-purchase `ProductReview` model, rating validation, and review submission.
- `apps/dashboard/` — Staff-only operational overview for inventory alerts, orders, reviews, and inquiries.
- `templates/` — Reusable HTML5 templates (`base.html`, `includes/`, app templates, and `errors/`).
- `static/` — Custom CSS3 design system (`css/main.css`), vanilla JS (`js/main.js`), and progressive GSAP animations (`js/animations.js`).
- `media/` — User/admin uploaded product and category images.

## Windows Setup Instructions

### 1. Create and Activate a Virtual Environment

In Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

In Windows Command Prompt (`cmd.exe`):

```bat
python -m venv .venv
.venv\Scripts\activate.bat
```

### 2. Install Dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Optional: Add Firebase Service Account Key

Copper Craft uses Django's built-in file-based SQLite (`db.sqlite3`) for admin panel, catalog, inventory, cart, and order management — no external MySQL server installation is needed.

Customer Google Sign-In uses Firebase Authentication (`FIREBASE_*` variables in `.env`). If you downloaded a Firebase Admin SDK Service Account JSON key from the Firebase Console, save it in the project root as `firebase-service-account.json` (git-ignored) and point `FIREBASE_SERVICE_ACCOUNT_KEY_PATH` in `.env` to it.

### 4. Configure Environment Variables

Copy `.env.example` to `.env` and fill in your real `DJANGO_SECRET_KEY` and Firebase/Razorpay configuration:

```powershell
Copy-Item .env.example .env
```

Generate a strong Django secret key:

```powershell
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

### 5. Create and Run Migrations

```powershell
python manage.py makemigrations
python manage.py migrate
```

### 6. Create a Superuser and Seed Initial Storefront Data

```powershell
python manage.py createsuperuser
python manage.py seed_copper_craft
```

### 7. Run the Development Server

```powershell
python manage.py runserver
```

Visit `http://127.0.0.1:8000/` for the storefront and `http://127.0.0.1:8000/admin/` for the Django Admin.

## Verification & Testing

```powershell
python manage.py check
python manage.py test
```

For production deployment checks:

```powershell
$env:DJANGO_SETTINGS_MODULE="config.settings.prod"
python manage.py check --deploy
python manage.py collectstatic --noinput
```
