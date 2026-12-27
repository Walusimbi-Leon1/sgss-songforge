# Psalm Static Photos

Place static cover images here when you are ready to render a batch of 6 videos (no images are pre-generated).

## Recommended Naming

Match the video `id` from `catalog/psalms/manifest.json` or `catalog/psalms/batches/batch-XXX.json`:

- `images/psalms/psalm-001-v1.jpg`
- `images/psalms/psalm-001-v2.jpg`
- `images/psalms/psalm-002-v1.jpg`
- `images/psalms/psalm-002-v2.jpg`
- `images/psalms/psalm-003-v1.jpg`
- `images/psalms/psalm-003-v2.jpg`

The workflow automatically detects `images/psalms/<id>.jpg` (or `.jpeg`, `.png`, `.webp`), or uses the explicit `image` field inside each batch JSON.
You can also pass a shared `fallback_image` path or `https://` URL when triggering the workflow.
