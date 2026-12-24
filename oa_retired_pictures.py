"""The retired pool pictures, recognised by CONTENT.

THE RETIRED TEN, BY CONTENT. The site's library still holds thousands of copies of the
retired pool images, and the subset with stripped filenames is invisible to every name
screen — three reached generations in one run that way. Their pixels are the one thing
a copy cannot strip: an 8x8 brightness fingerprint of each retired file, computed once
per run, checked in-page against every URL pick's actual bytes before it is used.
True = this pick IS one of the retired images by content; reject it.

Lifted out of oa_platform_picks on 2026-09-10 (A24): that module sits at its pinned ceiling and
the gate's two new lines of truth (it now says when and why it is NOT armed) had to be paid for;
the gate is one job - a parked folder, a fingerprint builder, an in-page check - with one caller.
A leaf: it imports nothing of the engine.
"""
import os as _os


_RETIRED_DIR = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                             'media_upload', '_replaced_images_2026-08-24')
_RETIRED_HASHES = None


def _retired_image_hashes():
    global _RETIRED_HASHES
    if _RETIRED_HASHES is None:
        hashes = []
        try:
            import subprocess as _sp
            for fn in _os.listdir(_RETIRED_DIR):
                if not fn.lower().endswith(('.png', '.jpg', '.jpeg', '.webp')):
                    continue
                r = _sp.run(['ffmpeg', '-v', 'quiet', '-i',
                             _os.path.join(_RETIRED_DIR, fn), '-vf',
                             'scale=8:8,format=gray', '-frames:v', '1',
                             '-f', 'rawvideo', '-'], capture_output=True, timeout=30)
                b = r.stdout[:64]
                if len(b) == 64:
                    avg = sum(b) / 64
                    hashes.append(''.join('1' if x > avg else '0' for x in b))
        except Exception as _e:
            # SAY WHAT DISARMED IT. A missing folder or a missing ffmpeg used to pass here in
            # silence and the gate simply did not exist for the run (A24, 2026-09-10).
            print(f"  retired-image gate NOT armed - {type(_e).__name__}: {str(_e)[:80]}")
        _RETIRED_HASHES = hashes
        if hashes:
            print(f"  retired-image gate armed: {len(hashes)} fingerprints")
        else:
            print("  retired-image gate NOT armed - no fingerprints could be made from "
                  f"{_RETIRED_DIR}")
    return _RETIRED_HASHES


# In-page: fetch the pick's bytes, draw 8x8, compare to the retired fingerprints.
# True = this pick IS one of the retired images by content; reject it.
_PICK_LOOKS_RETIRED_JS = """async (args) => {
    const {url, hashes} = args;
    if (!hashes || !hashes.length) return false;
    try {
        const r = await fetch(url, {credentials: 'same-origin'});
        if (!r.ok) return false;
        const bmp = await createImageBitmap(await r.blob());
        const c = new OffscreenCanvas(8, 8);
        const g = c.getContext('2d');
        g.drawImage(bmp, 0, 0, 8, 8);
        const d = g.getImageData(0, 0, 8, 8).data;
        const gray = [];
        for (let i = 0; i < 64; i++)
            gray.push(0.299 * d[i*4] + 0.587 * d[i*4+1] + 0.114 * d[i*4+2]);
        const avg = gray.reduce((a, b) => a + b, 0) / 64;
        const bits = gray.map(v => v > avg ? '1' : '0').join('');
        return hashes.some(h => {
            let dd = 0;
            for (let i = 0; i < 64; i++) if (h[i] !== bits[i]) dd++;
            return dd <= 10;
        });
    } catch (e) {
        return false;
    }
}"""
