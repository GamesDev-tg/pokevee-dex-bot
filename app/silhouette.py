"""Perceptual silhouette hashing for /guess Pokémon images.

Uses Pillow to build a binary foreground mask resized to 16x16 and computes a
64-bit difference hash (dHash). Works across re-uploads, resizes, and light
compression without requiring Telegram's file_unique_id to match.
"""

from io import BytesIO

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None  # type: ignore[assignment]


def compute_silhouette_hash(img_bytes: bytes) -> str | None:
    """Return a 16-char hex dHash of the image's silhouette, or None if unavailable."""
    if Image is None:
        return None
    try:
        img = Image.open(BytesIO(img_bytes)).convert("RGBA")
        # Composite onto white background so transparent PNGs become crisp silhouettes
        bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
        flat = Image.alpha_composite(bg, img).convert("L")
        # Resize to 9x8 for 64-bit horizontal gradient hash
        small = flat.resize((9, 8), Image.Resampling.BILINEAR)
        pixels = list(small.getdata())
        bits = 0
        for row in range(8):
            row_start = row * 9
            for col in range(8):
                bits = (bits << 1) | (1 if pixels[row_start + col] > pixels[row_start + col + 1] else 0)
        return f"{bits:016x}"
    except Exception:
        return None


def hamming_distance(hex_a: str, hex_b: str) -> int:
    try:
        return (int(hex_a, 16) ^ int(hex_b, 16)).bit_count()
    except ValueError:
        return 64


def find_best_silhouette_match(
    target_hash: str,
    known_hashes: dict[str, str],
    max_distance: int = 8,
) -> tuple[str, int] | None:
    """Return (pokemon_name, distance) for the closest hash within max_distance."""
    best_name: str | None = None
    best_dist = max_distance + 1
    for h, name in known_hashes.items():
        d = hamming_distance(target_hash, h)
        if d < best_dist:
            best_dist = d
            best_name = name
    if best_name is not None:
        return best_name, best_dist
    return None
