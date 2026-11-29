"""Pótlás: a Rust-gyorsító nincs átvéve; az átvett kód ilyenkor a tiszta Python-ágra esik vissza."""
RUST_AVAILABLE = False


def get_rust_module():
    raise RuntimeError("a Rust-kiegészítő nincs a Bridge-ben")
