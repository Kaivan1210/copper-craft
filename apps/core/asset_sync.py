import shutil
from pathlib import Path

from django.conf import settings
from PIL import Image, ImageEnhance, ImageFilter


def get_asset_source_pairs(static_images_dir: Path) -> list[tuple[Path, Path]]:
    """Map generated/uploaded storefront assets into static/images/ if present on disk."""
    artifact_root = (
        Path.home()
        / ".gemini"
        / "antigravity"
        / "brain"
        / "7cae6b01-c199-4a71-bc06-c01065e6588d"
    )
    products_dir = static_images_dir / "products"
    return [
        (artifact_root / "hero_pot_1_1796792455853.jpg", static_images_dir / "hero-pot-1.jpg"),
        (artifact_root / "hero_pot_2_1796792475993.jpg", static_images_dir / "hero-pot-2.jpg"),
        (artifact_root / "hero_pot_3_1796792487462.jpg", static_images_dir / "hero-pot-3.jpg"),
        (artifact_root / "hero_pot_4_1796792499256.jpg", static_images_dir / "hero-pot-4.jpg"),
        (artifact_root / ".user_uploaded" / "media_1796792340502_f2485bfd.jpg", static_images_dir / "hero-pots-collection.jpg"),
        (artifact_root / ".user_uploaded" / "media_1796792758197_cfcde19a.jpg", static_images_dir / "pot-collection-20.jpg"),
        (artifact_root / ".user_uploaded" / "media_1796795823471_76f9d354.jpg", static_images_dir / "upi-qr-default.jpg"),
        (artifact_root / "copper_matka_pot_1796800710468.jpg", static_images_dir / "cat-copper-water-pots.jpg"),
        (artifact_root / "copper_water_bottle_1796800726902.jpg", static_images_dir / "cat-copper-bottles.jpg"),
        (artifact_root / "copper_pitcher_set_1796800875763.jpg", static_images_dir / "cat-copper-jugs.jpg"),
        (artifact_root / "copper_hammered_glasses_1796800885799.jpg", static_images_dir / "cat-copper-glasses.jpg"),
        (artifact_root / "copper_handi_set_1796800898260.jpg", static_images_dir / "cat-copper-utensils.jpg"),
        (artifact_root / ".user_uploaded" / "media_1796876458695_7d26076d.jpg", static_images_dir / "copper-craft-logo.jpg"),
        (artifact_root / "artisan_copper_matka_workshop_1796889823412.jpg", static_images_dir / "brand-story-craft.jpg"),
        # High-definition AI studio photos for CC-WP-* copper water pots
        (artifact_root / "hero_pot_1_1796792455853.jpg", products_dir / "cc-wp-01.jpg"),
        (artifact_root / "cc_wp_02_modern_cylinder_1796910845686.jpg", products_dir / "cc-wp-02.jpg"),
        (artifact_root / "cc_wp_03_floral_engraved_1796910856877.jpg", products_dir / "cc-wp-03.jpg"),
        (artifact_root / "cc_wp_04_black_copper_1796910871517.jpg", products_dir / "cc-wp-04.jpg"),
        (artifact_root / "hero_pot_3_1796792487462.jpg", products_dir / "cc-wp-05.jpg"),
        (artifact_root / "cc_wp_06_designer_classic_1796910846117.jpg", products_dir / "cc-wp-06.jpg"),
        (artifact_root / "cc_wp_07_geometric_diamond_1796910858762.jpg", products_dir / "cc-wp-07.jpg"),
        (artifact_root / "cc_wp_08_wooden_handle_1796910871096.jpg", products_dir / "cc-wp-08.jpg"),
        (artifact_root / "cc_wp_09_royal_ribbed_1796910882850.jpg", products_dir / "cc-wp-09.jpg"),
        (artifact_root / "cc_wp_11_luxury_band_1796910847001.jpg", products_dir / "cc-wp-11.jpg"),
        (artifact_root / "cc_wp_12_ultra_satin_1796910857019.jpg", products_dir / "cc-wp-12.jpg"),
        (artifact_root / "cc_wp_13_hammered_deep_1796910871250.jpg", products_dir / "cc-wp-13.jpg"),
        (artifact_root / "hero_pot_4_1796792499256.jpg", products_dir / "cc-wp-15.jpg"),
        (artifact_root / "cc_wp_16_mountain_design_1796910843672.jpg", products_dir / "cc-wp-16.jpg"),
        (artifact_root / "cc_wp_17_texture_finish_1796910856523.jpg", products_dir / "cc-wp-17.jpg"),
        (artifact_root / "cc_wp_18_golden_royal_1796910876146.jpg", products_dir / "cc-wp-18.jpg"),
    ]


def _build_hd_grid_product_fallbacks(static_images_dir: Path, products_dir: Path) -> None:
    """Create 1000x1000 enhanced square fallback images for any grid-sliced pots lacking a studio shot."""
    grid_path = static_images_dir / "pot-collection-20.jpg"
    if not grid_path.is_file():
        return
    try:
        grid_image = Image.open(grid_path).convert("RGB")
    except OSError:
        return

    img_w, img_h = grid_image.size
    cell_w = img_w / 5.0
    cell_h = img_h / 4.0

    for idx in range(20):
        sku_code = f"cc-wp-{idx + 1:02d}.jpg"
        dst = products_dir / sku_code
        if dst.is_file():
            continue
        row, col = divmod(idx, 5)
        left = int(col * cell_w + cell_w * 0.025)
        right = int((col + 1) * cell_w - cell_w * 0.025)
        top = int(row * cell_h + cell_h * 0.015)
        bottom = int((row + 1) * cell_h - cell_h * 0.125)
        crop = grid_image.crop((left, top, right, bottom))

        # Center square frame without squishing the vessel proportions
        side = min(crop.width, crop.height)
        sq_left = max(0, (crop.width - side) // 2)
        sq_top = max(0, (crop.height - side) // 2)
        crop = crop.crop((sq_left, sq_top, sq_left + side, sq_top + side))

        # Progressive Lanczos upscale + unsharp clarity restoration
        mid = crop.resize((520, 520), Image.Resampling.LANCZOS)
        mid = mid.filter(ImageFilter.UnsharpMask(radius=1.2, percent=110, threshold=3))
        hd = mid.resize((1000, 1000), Image.Resampling.LANCZOS)
        hd = hd.filter(ImageFilter.UnsharpMask(radius=1.6, percent=135, threshold=2))
        hd = ImageEnhance.Sharpness(hd).enhance(1.18)
        hd = ImageEnhance.Contrast(hd).enhance(1.04)
        hd.save(dst, format="JPEG", quality=96, subsampling=0, optimize=True)


def sync_static_images() -> Path:
    """Copy missing storefront/logo images into static/images/ and build transparent PNG logo."""
    static_images_dir = Path(settings.BASE_DIR) / "static" / "images"
    products_dir = static_images_dir / "products"
    static_images_dir.mkdir(parents=True, exist_ok=True)
    products_dir.mkdir(parents=True, exist_ok=True)

    for src, dst in get_asset_source_pairs(static_images_dir):
        try:
            if src.is_file():
                # Always sync native studio photos for products_dir so sharper AI assets overwrite fallbacks
                if not dst.exists() or dst.parent == products_dir:
                    shutil.copy2(src, dst)
        except OSError:
            continue

    _build_hd_grid_product_fallbacks(static_images_dir, products_dir)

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
