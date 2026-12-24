import { BadgeTip } from './BadgeTip'
const TYPE_LABELS: Record<string, string> = {
  T2I:  'T2I',
  I2I:  'I2I',
  T2V:  'T2V',
  I2V:  'I2V',
  V2V:  'V2V',
  I23D: 'I2·3D',
  T2A:  'T2A',
  A2A:  'A2A',
  T2T:  'T2T',
}

const TYPE_VAR: Record<string, string> = {
  T2I:  '--color-t2i',
  I2I:  '--color-i2i',
  T2V:  '--color-t2v',
  I2V:  '--color-i2v',
  V2V:  '--color-v2v',
  I23D: '--color-i23d',
  T2A:  '--color-t2a',
  A2A:  '--color-a2a',
  T2T:  '--color-t2t',
}

// What each code MEANS, in the reader's words rather than the convention's. "I2·3D" and
// "A2A" tell a newcomer nothing, and until now nothing on the card explained them.
const TYPE_TIP: Record<string, string> = {
  T2I:  'Text to Image — describe something in words, get a picture back.',
  I2I:  'Image to Image — give it a picture, get a changed version back (edits, restyling, background removal).',
  T2V:  'Text to Video — describe something in words, get a video clip.',
  I2V:  'Image to Video — give it a still picture, get it animated into a clip.',
  V2V:  'Video to Video — give it a video, get a changed version back (restyle, upscale, remove the background).',
  I23D: 'Image to 3D — give it a picture, get a 3D model or mesh back.',
  T2A:  'Text to Audio — describe something in words, get sound or music.',
  A2A:  'Audio to Audio — give it a sound file, get a changed version back (voice conversion, cleanup).',
  T2T:  'Text to Text — text in, text out.',
}

interface Props {
  type: string
  size?: 'sm' | 'md'
}

export function TypeBadge({ type, size = 'sm' }: Props) {
  const upper = type.toUpperCase()
  const colorVar = TYPE_VAR[upper] ?? '--color-t2t'
  const label = TYPE_LABELS[upper] ?? type

  // The color is data-driven (one of 9 possible type vars picked at
  // runtime), so it can't be a Tailwind utility class — Tailwind's scanner
  // only recognizes complete literal class strings in source, not
  // interpolated ones like `text-[color:var(${colorVar})]`. Static layout
  // stays in className; the truly dynamic color pieces stay inline,
  // per Tailwind's own guidance for runtime-only values.
  // Mockup .tbadge: 16% tinted bg, no border, 4px radius.
  return (
    <BadgeTip tip={TYPE_TIP[upper] ?? `${upper} models.`}>
    <span
      className={`qcard-pill whitespace-nowrap rounded-tight font-bold tracking-label ${
        size === 'sm' ? 'px-snug py-px text-ui-2xs' : 'px-cozy py-0.5 text-ui-sm'
      }`}
      style={{
        color: `var(${colorVar})`,
        // OPAQUE, not a tint of nothing. Mixed into --color-pill-ground rather than
        // transparent: the same 16% of the type colour, but sitting on a solid pale (dark, in
        // dark mode) ground instead of on whatever picture happens to be behind the card.
        // The hue is unchanged; what changes is that the picture no longer bleeds through the
        // pill and drags the text down to its own tone. Measured 1.1:1 over a dark photo
        // before, 5.0-7.1:1 after, on dark, mid and bright photos alike.
        // Published as a VARIABLE only; the .qcard-pill rule paints from it. Seven places —
        // the Add-models grid, the catalog catalog, the run log, the delete and discovery
        // modals — and only inside a queue card does it get the blurred soft-edged treatment.
        // Handing over the variable ALONE left every badge everywhere else with no fill at all,
        // and applying the blur everywhere put ~1,100 blur filters on screen the moment the
        // catalog opened, which is what made "All" glitch. The queue card's own rule overrides
        // this background; everywhere else simply uses it.
        ['--pill-fill' as string]: `color-mix(in srgb, var(${colorVar}) 8%, var(--color-pill-ground))`,
      }}
    >
      {label}
    </span>
    </BadgeTip>
  )
}
