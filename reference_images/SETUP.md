# Reference Images Setup

Multi-view 3D models want the same object photographed from several fixed angles. This folder holds
those sets, and the automation matches the filenames to the slots a model asks for — so the names
below are not a convention, they are the lookup.

**None of these images are in git.** They are gitignored along with the rest of the media pools, so
a fresh checkout has this file and nothing else. That is what this document is for.

## The layout

One folder per subject, eight photos in each, identically named across every subject:

```text
reference_images/
  astronaut_helmet/    back.jpg  bottom.jpg  front.jpg  front_left.jpg
  chess_king/          front_right.jpg  left.jpg  right.jpg  top.jpg
  coffee_mug/          ...and the same eight in every folder
  crystal_geode/
  dragon/
  sports_car/
  succulent_plant/
  toy_fire_truck/
  vintage_suitcase/
  vintage_typewriter/
```

Ten subjects at present. The set is deliberately varied — a matte fabric toy, a chrome car, a
translucent geode, a plant — because a model that only ever sees one material handles one material.

## File naming — what to save as what

Angles are described from the **subject's** point of view, not the camera's. The two side views are
the ones people get backwards, so they spell it out.

| Filename | Which photo |
|---|---|
| `front.jpg` | Facing straight at the camera, symmetric |
| `back.jpg` | Rear view, directly opposite `front` |
| `left.jpg` | The subject's LEFT side — subject faces RIGHT in the frame |
| `right.jpg` | The subject's RIGHT side — subject faces LEFT in the frame |
| `front_left.jpg` | 3/4 angle, subject turned slightly LEFT |
| `front_right.jpg` | 3/4 angle, subject turned slightly RIGHT |
| `top.jpg` | Overhead, looking straight down |
| `bottom.jpg` | Underneath, looking straight up |

## Notes

- Keep white or light-grey backgrounds, and keep the lighting consistent across all eight — a
  reconstruction is only as good as the least consistent view.
- All eight should be JPG or PNG, under 10MB each.
- Do not rename or add suffixes. The automation looks for these exact filenames.
- Every subject needs all eight. A partial folder is worse than no folder, because it gets picked
  and then leaves slots empty.

## Adding a new subject

`tools/generate_multiview_sets.py` builds a set from a single photo. It is optional and needs the
heavy image dependencies listed in `requirements.txt`; hand-shot photos work just as well and are
often better.
