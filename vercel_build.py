"""
Vercel production build hook for Copper Craft.
Collects static files, runs migrations, seeds storefront items, and ensures superuser.
"""
import os
import subprocess
import sys


def run_step(args: list[str], allow_failure: bool = False) -> int:
    """Execute a manage.py command with stdout/stderr streamed directly."""
    cmd = [sys.executable, "manage.py", *args]
    print(f"[vercel_build] Running: {' '.join(cmd)}", flush=True)
    result = subprocess.run(cmd, check=False)
    if result.returncode != 0 and not allow_failure:
        raise SystemExit(result.returncode)
    return result.returncode


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")

    if os.environ.get("VERCEL") and not os.environ.get("DATABASE_URL", "").strip():
        print(
            "[vercel_build] ERROR: DATABASE_URL is not set in Vercel Environment Variables.\n"
            "Add your free Neon PostgreSQL connection string as DATABASE_URL and redeploy.",
            file=sys.stderr,
        )
        raise SystemExit(1)

    run_step(["collectstatic", "--noinput"])

    if os.environ.get("DATABASE_URL", "").strip():
        run_step(["migrate", "--noinput"])
        run_step(["seed_copper_craft", "--force"])
        if all(
            os.environ.get(key, "").strip()
            for key in (
                "DJANGO_SUPERUSER_USERNAME",
                "DJANGO_SUPERUSER_EMAIL",
                "DJANGO_SUPERUSER_PASSWORD",
            )
        ):
            run_step(["createsuperuser", "--noinput"], allow_failure=True)


if __name__ == "__main__":
    main()
