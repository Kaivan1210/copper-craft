import shutil
from pathlib import Path

from django.conf import settings
from PIL import Image


def get_asset_source_map(static_images_dir: Path) -> dict[Path, Path]:
    """Map generated/uploaded storefront assets into static/images/ if present on disk."""
    artifact_root = (
        Path.home()
        / ".gemini"
        / "antigravity"
        / "brain"
        / "7cae6b01-c199-4a71-bc06-c01065e6588d"
    )
    return {
        artifact_root / "hero_pot_1_1796792455853.jpg": static_images_dir / "hero-pot-1.jpg",
        artifact_root / "hero_pot_2_1796792475993.jpg": static_images_dir / "hero-pot-2.jpg",
        artifact_root / "hero_pot_3_1796792487462.jpg": static_images_dir / "hero-pot-3.jpg",
        artifact_root / "hero_pot_4_1796792499256.jpg": static_images_dir / "hero-pot-4.jpg",
        artifact_root / ".user_uploaded" / "media_1796792340502_f2485bfd.jpg": static_images_dir / "hero-pots-collection.jpg",
        artifact_root / ".user_uploaded" / "media_1796792758197_cfcde19a.jpg": static_images_dir / "pot-collection-20.jpg",
        artifact_root / ".user_uploaded" / "media_1796795823471_76f9d354.jpg": static_images_dir / "upi-qr-default.jpg",
        artifact_root / "copper_matka_pot_1796800710468.jpg": static_images_dir / "cat-copper-water-pots.jpg",
        artifact_root / "copper_water_bottle_1796800726902.jpg": static_images_dir / "cat-copper-bottles.jpg",
        artifact_root / "copper_pitcher_set_1796800875763.jpg": static_images_dir / "cat-copper-jugs.jpg",
        artifact_root / "copper_hammered_glasses_1796800885799.jpg": static_images_dir / "cat-copper-glasses.jpg",
        artifact_root / "copper_handi_set_1796800898260.jpg": static_images_dir / "cat-copper-utensils.jpg",
        artifact_root / ".user_uploaded" / "media_1796876458695_7d26076d.jpg": static_images_dir / "copper-craft-logo.jpg",
        artifact_root / "artisan_copper_matka_workshop_1796889823412.jpg": static_images_dir / "brand-story-craft.jpg",
    }


def sync_static_images() -> Path:
    """Copy missing storefront/logo images into static/images/ and build transparent PNG logo."""
    static_images_dir = Path(settings.BASE_DIR) / "static" / "images"
    static_images_dir.mkdir(parents=True, exist_ok=True)

    for src, dst in get_asset_source_map(static_images_dir).items():
        try:
            if src.is_file() and not dst.exists():
                shutil.copy2(src, dst)
        except OSError:
            continue

    logo_jpg = static_images_dir / "copper-craft-logo.jpg"
    logo_png = static_images_dir / "copper-craft-logo.png"
    if logo_jpg.is_file() and not logo_png.exists():
        try:
            rgba = Image.open(logo_jpg).convert("RGBA")
            px = rgba.getdata()
            cleaned = [
                (r, g, b, 0) if (r > 244 and g > 244 and b > 244) else (r, g, b, a)
                for r, g, b, a in px
            ]
            rgba.putdata(cleaned)
            bbox = rgba.getbbox()
            if bbox:
                pad = 8
                rgba = rgba.crop(
                    (
                        max(0, bbox[0] - pad),
                        max(0, bbox[1] - pad),
                        min(rgba.width, bbox[2] + pad),
                        min(rgba.height, bbox[3] + pad),
                    )
                )
            rgba.save(logo_png, format="PNG")
        except Exception:
            pass

    return static_images_dir
