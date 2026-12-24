"""The text the automation types into a form: styles, prompts and phrase banks.

Pure data, and nothing here knows anything about a run — no state, no imports, no functions.
That is exactly why it is the first thing lifted out of otoy_automation.py: 618 lines of
prose sat between the login code and the field-filling code, and every search for a helper
scrolled through all of it.

Kept as one file rather than split by media type because they are read the same way (pick a
random entry for the model's type) and adding a new type means adding one list here.

If you add a name, otoy_automation.py must import it explicitly — the import list there is
deliberately not a wildcard, so what the engine uses from this file can be read at a glance.
"""

# ─────────────────────────────────────────────
# STYLE OPTIONS (same for all models)
# ─────────────────────────────────────────────
# THE FALLBACK ONLY. What the picker is actually showing is read from the page — see
# oa_widgets.the_styles_this_site_offers — and this list is what a run falls back on when the
# page cannot be read. It is also what keeps style names out of the generic button pass
# (oa_profiles._BTN_STYLE derives from it), which used to be a second hand-written copy.
#
# BOTH SPELLINGS OF "no style", deliberately. Dev renamed "Auto" to "None" on 2026-09-09 when
# the picker became a dropdown; beta-prod and prod still say "Auto". The app runs against all
# three, so both names are real, and code that needs the no-style entry asks for it by meaning
# (oa_widgets.NO_STYLE) rather than by picking one of these words.
STYLES = [
    "None", "Auto", "Classic Anime", "Modern Anime", "Anime Figure",
    "Ultra Realism", "Ultra Realism V2", "Landscape", "Fantasy",
    "3D Render", "CG Animation", "Movie Animation", "Pixel Art",
    "Steampunk", "Cyberpunk", "Noir", "Vintage"
]

# ─────────────────────────────────────────────
# PROMPT BANK — type-specific prompts for generation
# ─────────────────────────────────────────────

PROMPTS_T2I = [
    # Landscape / Nature
    "Aerial view of terraced rice paddies flooded with sky reflection at golden hour",
    "A frozen waterfall on a cliff face at twilight, ice catching the last orange light",
    "Rolling sand dunes at dawn casting long blue shadows across the valley",
    "A pine forest in thick morning fog, shafts of light cutting through the canopy",
    "Lightning storm over the Atacama desert at night, purple sky, cracked salt flat",
    "Volcanic black sand beach with electric blue waves breaking at midnight",
    "Autumn maple forest path carpeted in orange and crimson leaves, soft overcast light",
    "Arctic tundra under full aurora borealis, green curtains reflected in a frozen lake",
    "Mangrove forest at low tide, roots tangled in still amber water",
    "Dust storm rolling over a Mesa in Monument Valley at sunset",
    "Bioluminescent bay glowing electric blue at 2am, a lone kayaker silhouetted",
    "Scottish highlands in early spring, snow-capped peaks and heather just starting to bloom",
    "Monsoon clouds building over a flat Indian landscape, one dirt road vanishing into it",
    "Underwater kelp forest in clear Pacific water, sunlight filtering through the canopy",
    "A narrow canyon slot with smooth sandstone walls glowing orange in reflected light",
    "Iceberg floating in mirror-calm fjord water, mist at the waterline",
    "A lone baobab tree on a red African plain at dusk, circumhorizon arc in the sky",
    "Cherry blossom petals falling over a quiet Kyoto canal at dawn",
    "Wildfire smoke turning the California sky deep amber, silhouetted eucalyptus",
    "Mountain lake so still it mirrors the granite peaks and storm clouds above perfectly",
    "Sunflower field stretching to the horizon in late afternoon light, single farmhouse far right",
    "Lavender fields in Provence with a stone farmhouse and thunderhead building behind it",
    "A remote lighthouse on a rocky Irish headland in a winter gale",
    "New Zealand fjord with sheer 1200-meter walls, thin waterfall threads, no boat visible",
    "Saharan oasis with date palms casting late shadows over rippled red sand",
    "Coral reef in the Red Sea, parrotfish and angelfish visible through the clear shallow water",
    "Patagonian grassland, guanacos in the middle distance, Torres del Paine behind clouds",
    "Birch grove in Russian winter, white trunks against blue-white snow and grey sky",
    "Tropical storm as seen from above the clouds, eye visible, towering cumulonimbus",
    "Sedimentary canyon in Utah showing millions of years of color banding in the walls",
    # Architecture / Urban
    "A brutalist Soviet-era concert hall overgrown with vines, golden hour",
    "Aerial view of Tokyo at blue hour, grid of lights stretching to the horizon",
    "The interior of a Baroque cathedral shot from the floor looking straight up into the dome",
    "A Moroccan riad courtyard at noon, geometric tile floor, single orange tree in center",
    "Rain-soaked Hong Kong street at 3am, neon reflecting in every puddle",
    "Abandoned Detroit factory, broken skylights, pigeons, snow on the factory floor",
    "A Swiss modernist train station in mountain fog, no people",
    "Narrow alleyway in Valletta, Malta, ornate Baroque balconies, drying laundry, noon light",
    "Frank Gehry-style titanium building in afternoon sun, city behind it",
    "Underground cave converted into a wine cellar, candlelit, ancient stone walls",
    "Brutalist housing block in East London at dawn, mist in the courtyard",
    "A traditional Norwegian stave church in heavy snowfall",
    "Glass skyscraper interior atrium looking up, structural steel and daylight",
    "Istanbul Grand Bazaar alley, copper lanterns, carpet stalls, morning light entering from above",
    "Art Deco cinema facade in Mumbai, peeling paint, still beautiful, monsoon clouds behind",
    "A geodesic dome greenhouse in Iceland filled with tropical plants, snow visible outside",
    "Shipping container architecture office in Cape Town, bougainvillea growing up one side",
    "Roman aqueduct ruin cutting through a modern Spanish suburb, cars underneath",
    "A brutalist university library in concrete with a dramatic cantilevered section",
    "Bamboo forest path in Arashiyama, perfectly symmetrical, late afternoon light",
    # Portraits / People
    "Portrait of an elderly Mongolian nomad woman with weathered skin, warm tent light",
    "A Sikh elder with full white beard and deep blue turban, soft window light from left",
    "Young dancer backstage at an opera house, makeup on, tutu, a single spotlight through a gap",
    "Portrait of a fisherman mending nets at dusk, face deeply tanned, hands enormous",
    "A child in a favela alleyway looking directly into camera, serious expression, vivid color",
    "Close-up portrait of a geisha with face paint being applied, reflection in the mirror",
    "A Maasai warrior holding a spear, red robes, Rift Valley horizon behind him",
    "Elderly Japanese potter at the wheel, concentration absolute, clay-covered hands",
    "A street musician in New Orleans, trumpet, rain, neon of Bourbon Street",
    "Young woman in a West African market, head wrap, direct gaze, market stalls crowded behind",
    "Deep-sea commercial diver portrait in full gear, worn equipment, offshore rig behind",
    "A chef mid-service, sweat, focused, kitchen fire light catching the side of the face",
    "Portrait of a Tibetan monk at prayer, dawn light through monastery window",
    "Young climate researcher in Antarctica checking equipment, blizzard building behind",
    "A coal miner at end of shift, face blackened except where eyes were protected by goggles",
    # Sci-fi / Futuristic
    "A generation ship traveling between stars, interior cross-section showing forests and cities inside",
    "Terraformed Mars surface with thin atmosphere haze, a colony dome on the horizon, rust plains",
    "Deep space mining platform extracting minerals from an asteroid belt, Jupiter visible",
    "A orbital ring megastructure around Earth seen from the ISS, continents visible below",
    "First contact — a non-humanoid alien vessel in low orbit, bioluminescent, massive",
    "A city submerged but still inhabited — towers extending above water, people in pressurized vehicles",
    "Neural interface surgery in progress, holographic brain scan floating above the patient",
    "A derelict alien spacecraft interior, unknown script on the walls, dust, one working light",
    "Autonomous construction robots building a lunar habitat at the edge of a crater",
    "A sleeper ship corridor, 10,000 cryopods stretching into the dark, one pod open",
    "Quantum computer core — crystalline, blue, the size of a concert hall",
    "Post-scarcity city where architecture has no load-bearing constraints, impossible forms",
    "A battle-damaged mech standing in the ruins of a coastal city, tide coming in",
    "Alien ocean world, gas giant filling the sky, a submersible exploring the thermocline",
    "The first permanent Martian city photographed from orbit at night, scattered lights",
    # Fantasy / Magical
    "A library that exists inside a dream, books floating, staircases that defy gravity",
    "The moment a volcano erupts beneath a magical ley line, energy arcing across the sky",
    "An ancient dragon asleep in a mountain cave, treasure half-buried under its body",
    "A medieval apothecary interior, hundreds of vials, dried herbs, a glowing cauldron",
    "The ruins of an elven city being reclaimed by an ancient forest, vines through arches",
    "A sky archipelago — islands floating at different altitudes, waterfalls dropping into cloud",
    "A sorcerer's study at the top of a leaning tower, star charts, orrery, midnight",
    "The underworld marketplace, demons and mortals trading, brimstone architecture",
    "A sea serpent cresting a wave in a storm, a tall ship tiny beside it",
    "An ice palace at the north pole, aurora visible through the walls",
    "A forest clearing where time has stopped — animals mid-leap, rain suspended, leaves frozen",
    "A map that is a real place — you are standing on it and it is the landscape",
    "The forge where legendary weapons are made, every blow illuminating the mountain around it",
    "A living forest — trees that walk slowly, elk-sized fungi, phosphorescent moss everywhere",
    "A ghost city that exists only at midnight, solid until 1am, then dissolving into mist",
    # Abstract / Artistic
    "Pure color field study — ultramarine blue gradating into transparent gold, no forms",
    "The geometry of a nautilus shell blown up to architectural scale, marble, afternoon light",
    "A topographic map rendered as a three-dimensional relief in copper, aerial view",
    "Sound waves from a cello made visible as colored light in a dark room",
    "The view from inside a soap bubble just before it bursts, iridescent, the world distorted",
    "A single candle in total darkness, photographed with extreme dynamic range",
    "Aerial thermal map of a city at night, heat signatures only, no visible light",
    "A Persian carpet pattern extrapolated into an infinite architectural space",
    "The cross-section of a geode as large as a house, amethyst crystals the size of spars",
    "Movement of a murmuration of starlings frozen at peak complexity, warm sunset light",
    "A glass prism splitting white light, the spectrum landing on white plaster",
    "The rings of Saturn in close detail, showing the gaps and shepherd moons",
    "An equation written in neon light on a blackboard in an empty school at night",
    "The color inside a total solar eclipse, corona visible, planets appearing",
    "A satellite dish array photographed from directly above at sunset, long shadows",
    # Wildlife / Animals
    "A humpback whale breaching in slow motion, water cascading, grey Pacific sky",
    "Snow leopard on a high-altitude ridge in winter, tail wrapped around body, looking down",
    "Emperor penguin colony in a whiteout blizzard, huddled mass, orange beaks visible",
    "A wolf pack in Yellowstone crossing a frozen river in early morning",
    "Giant Pacific octopus at 30 meters depth, textured seafloor, filtered light",
    "A family of mountain gorillas in Uganda forest, rain, close portrait of the silverback",
    "Peregrine falcon at the moment of stooping, wings folded, speed blur",
    "African painted wolf pack watching a kill from a distance, sunset behind them",
    "A polar bear swimming in Arctic melt water, face above the surface, ice behind",
    "Monarch butterfly migration — millions covering every tree in a Mexican forest",
]

PROMPTS_I2I = [
    # Style transformations
    "Render this as a hand-engraved copper plate illustration from a Victorian scientific journal",
    "Reinterpret this as a woodblock print in the style of Hiroshige, flat color planes",
    "Transform this into a charcoal study on kraft paper with white chalk highlights",
    "Repaint this as a Dutch Golden Age oil painting with the original's composition preserved",
    "Render this as a Soviet-era constructivist propaganda poster, bold angles, limited palette",
    "Translate this into a Japanese ink wash painting with minimal brushwork and negative space",
    "Convert to a Risograph print aesthetic — two-color overlay, slight misregistration",
    "Reinterpret as a hand-drawn architectural blueprint, white on blueprint blue",
    "Paint this in the style of an 18th-century watercolor botanical illustration",
    "Transform into a 1970s Italian genre film poster — high contrast, dramatic typography",
    "Render as a technical cross-section diagram with labels and measurement annotations",
    "Reinterpret as a Polaroid photograph from 1982, slightly faded, hand-labeled",
    "Convert to a stained glass window interpretation, leading lines visible",
    "Render this as an embroidered textile panel, visible thread texture and cross-stitch",
    "Transform into a halftone newspaper photograph from the 1950s, slightly yellowed",
    "Interpret this as a linocut print — stark black and white, hand-carved texture evident",
    "Repaint as an Impressionist study, broken brushwork, dappled light everywhere",
    "Convert to an animated film still — clean lines, painterly backgrounds, 1950s Disney register",
    "Render as a geological survey illustration with cross-hatching and tonal washes",
    "Transform into a studio photograph from 1920s Hollywood, high-key lighting, soft focus",
    # Material and physical transformations
    "Make every surface appear to be carved from a single piece of veined white Carrara marble",
    "Transform all solid elements into hand-blown borosilicate glass, transparent and delicate",
    "Convert all architecture and objects to ancient weathered bronze, green patina",
    "Render everything as if constructed from raw unfinished concrete with visible formwork marks",
    "Make all structures appear to be woven from natural rattan and bamboo",
    "Transform the scene as if everything is cast in deep amber resin with inclusions visible",
    "Convert to a ceramic aesthetic — matte glaze, visible throwing marks on round forms",
    "Render everything as if constructed from raw oxidized steel plate and exposed fasteners",
    "Make all forms appear to be origami — folded paper planes, visible crease lines everywhere",
    "Transform into a world made of polished obsidian — reflective black surfaces throughout",
    "Render as if every material is hand-hammered copper sheeting with visible hammer marks",
    "Make all architectural elements appear grown from coral rather than built",
    "Convert to an ice sculpture aesthetic — translucent blue-white throughout",
    "Transform everything into a mosaic of small ceramic tiles with grout lines visible",
    "Make the entire scene look as though it were made from aged, cracked leather",
    # Era and temporal transformations
    "Reimagine this as it would have looked in 1905, before the automobile era",
    "Transport this scene to 1940s wartime — rationing, searchlights, blackout colors",
    "Set this in 1970s New York — decay, energy, film grain, specific color temperature",
    "Reimagine 200 years in the future — nature and architecture have merged",
    "Show this same moment at the height of the Roman Empire",
    "Transport to the American frontier, circa 1870, daguerreotype quality",
    "Show how this would look after 50 years of abandonment and nature reclamation",
    "Reimagine in the aesthetic of the 1984 Apple Macintosh era — bitmap, monochrome",
    "Show this during the Little Ice Age — colder, darker, frost on every surface",
    "Set this during the Silk Road peak — merchant caravans, incense, merchant architecture",
    "Transport to the world of Art Deco 1929 — chrome, streamlining, optimism, zigzag",
    "Show this 10,000 years from now — archaeological layers, erosion, deep time",
    "Reimagine during the Renaissance — scientific curiosity meets spiritual symbolism",
    "Transport to Edo period Japan — ukiyo-e woodblock color palette and composition",
    "Show this the morning after a massive snowstorm, everything softened by three feet of white",
    # Atmospheric and lighting changes
    "Shift the lighting to a blood-red sunset through wildfire smoke",
    "Add a total eclipse — the corona, the sudden dark, stars appearing at midday",
    "Bathe everything in the flat shadowless light of an overcast winter afternoon",
    "Add a violent thunderstorm — lightning mid-strike, rain in sheets, power in the air",
    "Shift to deep blue pre-dawn, the moment before first light, everything in silhouette",
    "Add a borealis overhead — green and purple curtains reflected in wet streets below",
    "Transform the light to late Saharan afternoon — sand in the air, visibility dropping",
    "Add a dense Pacific fog rolling in — visibility 10 meters, sound dampened, shapes dissolving",
    "Light this entirely by a single flaming torch — warm directional, deep shadows",
    "Transform to noon in a heat wave — bleached colors, mirages on hot surfaces",
    "Add a lunar eclipse — deep blood-red moon, unusual shadow angles",
    "Shift to the green light just before a tornado — ominous, still, electric",
    "Add bioluminescent lighting — everything lit from below by cool blue-green living light",
    "Transform to the specific amber light of a sodium street lamp at 2am in rain",
    "Add a sandstorm at the horizon — wall of orange approaching, blue sky still above",
    # Color grade and treatment
    "Push to a desaturated teal-and-orange cinema color grade, high contrast",
    "Apply a bleach bypass look — colors preserved but contrast driven hard into the whites",
    "Convert to a muted Wes Anderson palette — pastel, symmetrical, warm and nostalgic",
    "Apply a cold clinical grade — blue-shifted highlights, cyan in the shadows",
    "Push to maximum saturation — every color at full vibrancy, no muted tones",
    "Apply a vintage Super 8 look — warm gate, light leaks, faded blacks",
    "Grade to monochrome infrared — foliage white, sky black, skin luminous",
    "Apply a cyanotype process aesthetic — Prussian blue tones, UV-light feel",
    "Convert to the warm two-strip Technicolor palette of 1940s Hollywood musicals",
    "Apply an extreme high-key grade — whites blown out, colors washed, editorial clean",
]

PROMPTS_T2V = [
    # Cinematic nature sequences
    "Slow aerial pullback from a single tree to reveal a vast old-growth forest canopy stretching to the horizon",
    "Time-lapse of a thunderstorm building over the ocean, entire cloud system visible, accelerated",
    "Tracking shot following a river from mountain source to ocean over thirty seconds",
    "Drone orbit around a waterfall, spray catching sunlight, mist drifting sideways",
    "Time-lapse of a desert day — sand shadows rotating, temperature mirage at noon, stars returning",
    "Underwater dolly shot through a coral reef, schools of fish parting around the camera",
    "Slow push into the surface of a glacier, crevasses getting larger, blue deepening",
    "Aerial reveal of a salt flat, camera rising from ground level to 500 meters, horizon bending",
    "Continuous shot: forest floor → trunk → canopy → open sky → clouds → space",
    "Time-lapse of tide coming in over mudflats, birds working the advancing waterline",
    "Slow-motion avalanche on a steep alpine face, powder cloud building as it descends",
    "Tracking shot along a cliff edge at bird height, ocean 200 meters below, wind in the lens",
    "Time-lapse of wildflowers opening across an alpine meadow over a single morning",
    "Orbit shot around a solitary volcanic island emerging from the Pacific, lava hissing at shore",
    "Underwater tracking shot of a whale swimming directly away, getting smaller, ocean deepening",
    # Urban / architectural
    "Golden hour hyperlapse through midtown Manhattan — pedestrians, traffic, light rotating",
    "Push through a Venice canal at night, reflections breaking on the bow wave",
    "Time-lapse of a construction site from foundation to topped-out structure over a year",
    "Tracking shot down a rain-soaked Seoul street at midnight, neon reflecting everywhere",
    "Slow dolly revealing the interior of an empty cathedral, dust in light shafts",
    "Drone reveal: pushing through fog to suddenly find a lit city below at night",
    "Time-lapse of a street market setting up from empty pre-dawn to peak chaos",
    "Continuous walk through a souk — sound and vision narrowing as the crowd thickens",
    "High crane shot looking straight down at a traffic intersection over 24 hours, compressed",
    "Slow push toward a skyscraper facade in rain, windows multiplying into reflection",
    # Character and human movement
    "Slow motion portrait of a face during a long-exposure flash — light trailing, features sharp",
    "Tracking shot of a marathon runner from kilometer one to finish line, body telling the story",
    "Continuous hand-held follow of a chef through full dinner service, never cutting",
    "Slow motion of a craftsman's hands at work — details visible that normal speed conceals",
    "Tracking shot of a figure walking through a crowd, everyone else in slow motion",
    "Portrait: a subject sitting still while weather changes around them over one day",
    "Slow push toward a performer on stage, lighting changing, audience dissolving into dark",
    "Continuous shot of a painter's brush applying paint to canvas, building a painting from white",
    "Tracking shot of a dancer across an empty industrial floor, one continuous take",
    "Slow motion of an athlete at the peak moment — the diver at full extension, the jumper mid-air",
    # Atmospheric and elemental
    "Slow motion of rain hitting a still puddle surface, rings interfering, droplets frozen mid-air",
    "Time-lapse of snow accumulating on a pine branch until the branch releases it",
    "Single candle flame in a dark room — the quality of the light changing as the room cools",
    "Slow motion of fog flowing through a mountain pass, filling it from the bottom up",
    "Continuous shot of a fire from first match to full blaze to ash, accelerated",
    "Slow motion of a wave breaking — the tubing, the lip, the whitewater, all distinct",
    "Time-lapse of clouds building over a mesa over 48 hours, compressed to 20 seconds",
    "Slow motion of lightning branching across a frame, the follow-on light, the dark returning",
    "Smoke rising from a chimney in winter, freezing air causing it to behave strangely",
    "Ice forming on a window pane overnight, dendrites growing in real time",
    "A rising tide photographed from a fixed point over six hours — the sea approaching",
    "Slow motion of a match being struck, the chemical light building, the flame finding steady state",
    "Dust in a sunbeam — Brownian motion visible, the beam moving as the sun moves",
    "Tracking the path of a single leaf falling from a tall tree in autumn, all the way to ground",
    "Time-lapse of bread rising and then baking — yeast and heat as drama",
    # Wildlife and natural motion
    "Slow motion of a peregrine falcon's stoop — the dive, the acceleration, the strike",
    "Tracking shot of a cheetah at full speed across open savanna, camera at ground level",
    "Slow motion of a whale's tail fluke breaking the surface and then diving",
    "Continuous overhead shot of a school of tuna, the shape of the school shifting",
    "Tracking shot following a wolf pack moving through Yellowstone winter landscape",
    "Slow motion of a hummingbird at a flower — wing motion, hovering, the tongue",
    "Continuous shot of a murmuration of starlings over Rome at sunset — the shape changing",
    "Time-lapse of a spider building a web from anchor points to finished spiral",
    "Slow motion of a dolphin surfing a bow wave, seen from underwater",
    "Tracking a salmon upstream through rapids — persistence, color, exhaustion visible",
    # Abstract and experimental
    "Macro time-lapse of crystallization forming in a supersaturated solution",
    "Slow motion of paint being dropped into water — billowing plumes in slow expansion",
    "Time-lapse of rust forming on iron plate — the color spreading from pinpoints outward",
    "Slow motion of a soap bubble at the moment of bursting — the film thinning, then gone",
    "Tracking shot through a particle accelerator tunnel, data-center scale machinery",
    "Slow motion of magnetized iron filings being introduced to a strong magnet",
    "Time-lapse of a compost heap decomposing over a season — color, texture, mass changing",
    "Macro push into the surface of a vinyl record playing, the needle vibrating visibly",
    "Slow motion of molten glass being blown — the gather, the breath, the form emerging",
    "Time-lapse of a lithograph stone being drawn, etched, printed, and cleaned",
    "Slow motion of a gyroscope precessing — the physics of it, beautiful and counterintuitive",
    "Tracking through an operating server farm, heat haze visible from the racks",
    "Slow motion of a wine glass singing — the resonance visible in the water surface",
    "Time-lapse of a tidal pool from empty to full and back over 12 hours",
    "Slow motion of a deck of cards being shuffled — individual cards visible mid-arc",
]

PROMPTS_I2V = [
    # Camera movements applied to stills
    "Apply a slow drone pullback revealing the wider context of what this image contains",
    "Add a gentle push-in toward the most interesting element, as a cinematographer would choose",
    "Apply a parallax effect — foreground and background moving at different rates as camera pans",
    "Add a slow 360-degree orbit of the subject, keeping it centered throughout",
    "Apply a vertigo zoom effect — dolly out while zooming in, subject stays the same size",
    "Add a slow crane-up from ground level to aerial height, subject remaining in frame",
    "Apply a smooth slide reveal from one side — as if a panel is opening to show the scene",
    "Add a gentle handhold drift — as if the camera is breathing, subtle organic movement",
    "Apply a slow rack focus from foreground to background, blurring each in sequence",
    "Add a pedestal-up movement — camera rising straight, keeping the horizon line",
    "Apply a Dutch angle slowly correcting to level, as if finding stability",
    "Add a zoom to a specific detail, dwelling on it, then easing back to full frame",
    "Apply a lateral tracking shot — as if on rails moving parallel to the scene",
    "Add a very slow diagonal push from bottom-left to top-right of frame",
    "Apply a reveal: starting black, iris opening to full frame over 3 seconds",
    # Environmental and atmospheric effects
    "Add wind — everything that can move does, hair and fabric responding to the same source",
    "Introduce gentle rain falling across the scene, puddling where surfaces allow",
    "Add rising heat shimmer across the lower third of the frame",
    "Introduce a light mist rolling in from one side, softening the far elements first",
    "Add realistic cloud shadow movement across the scene, light alternating",
    "Introduce dust particles catching the light — visible in shafts, drifting slowly",
    "Add the ambient motion of fireflies appearing at dusk, blinking at random intervals",
    "Introduce snow beginning to fall — first a few flakes, then increasingly dense",
    "Add the specific shimmer of strong direct sun on reflective surfaces",
    "Introduce a candle or lamp being lit off-camera, the warm light touching the scene",
    "Add smoke rising from any chimney, stack, or fire source present in the image",
    "Introduce falling leaves — autumn-appropriate, drifting in a gentle diagonal",
    "Add the water surface motion if any body of water is present — ripples, reflections",
    "Introduce early morning mist dissipating as the sun rises higher",
    "Add the specific movement of tall grass or wheat in wind — a wave pattern",
    # Subtle subject animation
    "Add a slight breathing movement to any person or animal in the frame",
    "Animate any eyes present with a blink at natural human intervals",
    "Add micro-expressions to any face — a subtle smile forming, a thought crossing",
    "Animate any fabric or clothing with the physics of a gentle interior air movement",
    "Add the specific fidget of a hand — a finger tap, a subtle adjustment",
    "Animate hair with a light indoor air current moving through it",
    "Add a subtle weight shift — a person redistributing their balance, imperceptibly",
    "Animate any flowers with the slow opening motion of a time-lapse",
    "Add the specific lean-in of attention — a person drawn toward something off-frame",
    "Animate any fire or flame with realistic turbulent flickering physics",
    "Add the paw or tail motion of any animal in resting position",
    "Animate water pouring from any vessel that contains it",
    "Add the motion of a boat or floating object on any water surface",
    "Animate any mechanical elements — clocks, gears, wheels — with appropriate rotation",
    "Add the specific movement of smoke rising from any burning element",
    # Light and time effects
    "Apply the passage of a cloud shadow across the scene from left to right",
    "Add the rotation of hard sunlight — 30 minutes compressed, shadows sweeping",
    "Apply a cinematic day-to-night transition, stars appearing, lights switching on",
    "Add the specific quality of magic hour light — getting warmer, then fading",
    "Apply a lightning flash — the scene illuminated differently for one frame",
    "Add neon signs or interior lighting flickering with realistic voltage variation",
    "Apply the gradual brightening of dawn — darkness lifting from the scene over 10 seconds",
    "Add a power outage and return — the lights cut, then flicker back on",
    "Apply the effect of a full moon rising, lighting the scene from the right at low angle",
    "Add the subtle light shift of clouds thinning over a hazy afternoon scene",
    "Apply a sunrise in real time — the specific color progression from indigo to gold",
    "Add the emergency-light pulse of police or ambulance strobes off-frame",
    "Apply the projected movement of a film or TV playing out of frame, light on the subject",
    "Add interior fireplace light — warm, directional, flickering, illuminating the near wall",
    "Apply a gradual fog thickening — distant elements disappearing first, eerily",
    # Dramatic and narrative animation
    "Add the approach of something large from off-frame left — shadow preceding it",
    "Apply the aftermath of impact — vibration settling, dust clearing, stillness returning",
    "Add the sensation of extreme height — a subtle vertigo movement, wind increasing",
    "Apply the approach of a storm — light changing, pressure dropping, animals reacting",
    "Add the moment of recognition — a subtle sharpening of focus, energy in the frame",
    "Apply a slow hold and then release — like a breath being exhaled after tension",
    "Add the sense of vast space — the scene breathing outward, scale becoming apparent",
    "Apply the feeling of being watched — ambient tension without a visible source",
    "Add the approach of night — colors desaturating, shadows lengthening, temperature dropping",
    "Apply the first light of hope after darkness — a single beam, then gradual warmth",
]

NEGATIVE_PROMPTS = [
    "blur, distort, and low quality",
    "low quality, blurry, distorted, ugly",
    "bad anatomy, poorly drawn, low resolution",
]

PROMPTS_V2V = [
    "Apply a slow cinematic push-in toward the main subject of this video",
    "Add rain falling across the entire scene, puddles forming on flat surfaces",
    "Transform the color grade to a warm golden-hour tone throughout",
    "Apply slow motion to the most dynamic moment in the clip",
    "Add a dramatic storm system building in the background sky",
    "Convert the footage to a black and white noir aesthetic with high contrast",
    "Apply a vintage 8mm film look with gate flicker and warm fade",
    "Slow the clip to 25% speed and add motion blur between frames",
    "Add snow beginning to fall across the scene from above",
    "Transform the lighting to deep blue pre-dawn ambience",
    "Apply a teal-and-orange cinema color grade throughout",
    "Add fog rolling in from the edges of the frame",
    "Convert to infrared look — foliage white, sky black, skin luminous",
    "Add lightning flashes illuminating the scene at irregular intervals",
    "Apply a heat shimmer effect across the lower third of the frame",
    "Transform to look like footage shot on a 1970s Super 8 camera",
    "Add aurora borealis in the sky portion of the video",
    "Apply a desaturated bleach bypass look with crushed blacks",
    "Add bioluminescent glow to any water elements in the scene",
    "Transform the scene from day to dusk over the course of the clip",
    "Apply dramatic rack focus pulls between foreground and background",
    "Add falling autumn leaves drifting through the frame",
    "Convert to a dreamy soft-focus aesthetic with lifted shadows",
    "Apply a neon-noir color grade — deep blacks, vivid cyan and magenta",
    "Add volumetric god rays cutting through any gaps in the scenery",
]

PROMPTS_I23D = [
    "Generate a clean low-polygon 3D mesh faithful to the object's silhouette",
    "Create a photorealistic 3D model with surface texture matching the image",
    "Produce a 3D scan-quality model with accurate depth and proportions",
    "Generate a 3D model optimized for real-time rendering with clean topology",
    "Create a detailed 3D sculpture preserving all surface detail from the image",
    "Produce a 3D model with complete 360-degree geometry from this single view",
    "Generate a high-fidelity 3D asset suitable for game engine import",
    "Create a 3D model with physically accurate material properties",
    "Produce a lightweight 3D mesh with optimized polygon count",
    "Generate a 3D model with separated material zones for texturing",
    "Create a dimensionally accurate 3D reconstruction from this photograph",
    "Produce a 3D model preserving micro-surface detail for close-up rendering",
    "Generate a 3D asset with clean UV unwrap and texture bake",
    "Create a stylized low-poly 3D interpretation of the subject",
    "Produce a 3D model with accurate ambient occlusion baked in",
    "Generate a complete 3D model including back faces inferred from context",
    "Create a 3D model suitable for 3D printing with watertight geometry",
    "Produce a character-ready 3D mesh with edge loops suited for animation",
    "Generate a 3D environment prop with instancing-ready geometry",
    "Create a 3D model with specular and roughness maps derived from the image",
]

PROMPTS_T2A = [
    "A sweeping orchestral score building from quiet strings to full brass and percussion",
    "Ambient electronic soundscape with slow evolving pads and subtle field recordings",
    "Acoustic guitar fingerpicking in a warm reverberant room, melancholic and intimate",
    "Driving cinematic percussion with deep taiko drums and brass stabs",
    "A solo piano piece in the style of Satie — sparse, unhurried, contemplative",
    "Upbeat jazz trio — walking bass, brushed snare, and piano comping",
    "Deep bass-heavy electronic music with filtered synths and industrial textures",
    "Traditional Japanese koto and shakuhachi in a meditative pentatonic piece",
    "A tense thriller underscore — low strings, staccato brass, building dread",
    "Bright acoustic folk with fingerpicked guitar, fiddle, and light percussion",
    "Ethereal choir vocals layered with reverb, evolving slowly like a drone",
    "Retro 80s synthwave with arpeggiated bass, gated reverb snare, and lead synth",
    "A children's music box melody, simple and nostalgic, slightly detuned",
    "Epic fantasy battle music with full orchestra and thundering war drums",
    "Soft lo-fi hip-hop beat with vinyl crackle, muted chords, and lazy rhythm",
    "Minimalist modern classical — prepared piano with extended technique",
    "A tense pizzicato string piece that accelerates toward a sudden silence",
    "Tropical house groove with steel drums, synth bass, and shaker",
    "Dark ambient drone — slowly morphing low-frequency tones with distant metallic resonance",
    "Uplifting corporate background music — clean guitar, light piano, forward momentum",
]

PROMPTS_A2A = [
    "Convert this audio to a lush orchestral arrangement preserving the original melody",
    "Transform this recording to sound as if performed in a large Gothic cathedral",
    "Apply a vintage vinyl record aesthetic — warm EQ, surface noise, slight pitch drift",
    "Remaster this audio with modern loudness standards and enhanced stereo width",
    "Transform the instrumentation to a solo acoustic piano performance",
    "Apply a lo-fi treatment — tape saturation, reduced high frequencies, light flutter",
    "Convert this to an 8-bit chiptune arrangement using the original composition",
    "Transform to a jazz combo interpretation with swing feel and improvisation",
    "Apply a heavy reverb and delay treatment for a cavernous ambient version",
    "Convert this orchestral piece to a solo string quartet arrangement",
    "Transform to sound like a recording made on location with natural room acoustics",
    "Apply a telephone filter effect — narrow bandwidth, slight distortion",
    "Convert this to a music box arrangement, delicate and mechanical",
    "Transform to a cinematic epic version with full orchestra and choir added",
    "Apply heavy tape compression with subtle wow and flutter for warmth",
    "Convert to an acoustic unplugged version with live performance feel",
    "Transform the tempo to half-time while preserving pitch and clarity",
    "Apply a stereo widening treatment that extends the soundstage dramatically",
    "Convert this to a solo cello performance with natural room tone",
    "Transform to a minimalist version — remove all but the core melodic elements",
]

# Short descriptive words used to fill SECONDARY text fields (negative prompt,
# style hint, reference description, etc.) — NOT the main prompt textarea.
# Kept simple so they're valid for image, video, and audio contexts alike.
_DESCRIPTIVE_WORDS = [
    # Visual
    "bright", "dark", "vivid", "soft", "sharp", "warm", "cool", "hazy",
    "colorful", "muted", "crisp", "rich", "stark", "clean", "gritty",
    "cinematic", "atmospheric", "natural", "modern", "classic", "minimal",
    "lush", "layered", "textured", "detailed", "focused", "realistic",
    "dramatic", "elegant", "rough", "polished", "deep", "airy",
    # Motion / temporal
    "fluid", "dynamic", "flowing", "sweeping", "still", "drifting", "steady",
    # Tonal / emotional
    "bold", "gentle", "calm", "intense", "serene", "subtle", "raw", "refined",
    "energetic", "heavy", "light", "dense", "open", "tight", "free",
    # Audio-adjacent. The four that ALSO appear under Visual — crisp, deep, bright, warm — were
    # listed here as well, which is a reasonable thing to do when you are grouping words by what
    # they describe and the wrong thing to do in a list something picks from at random. The bank
    # read as 76 words and held 70, with six of them twice as likely as the rest for no reason
    # anybody chose. They are still in the bank; they are in it once.
    "loud", "quiet", "resonant", "smooth",
    # Universal quality adjectives (sharp and hazy likewise live under Visual)
    "fast", "slow", "clear", "blurred", "saturated", "desaturated", "grainy",
    "pristine", "weathered", "ancient", "futuristic",
]

# Used for scene TEXT fields (CSM 1b etc.) that require actual speech sentences.
_SPEECH_PHRASES = [
    "Hello there, how are you doing today?",
    "The weather outside looks absolutely beautiful right now.",
    "I've been working on this project for a few weeks now.",
    "Let me tell you about something interesting I discovered.",
    "Can you help me find the nearest coffee shop please?",
    "This is a sample of conversational speech for testing.",
    "The quick brown fox jumps over the lazy dog.",
    "I really enjoy listening to music while I work.",
    "What would you like to do this afternoon?",
    "Please repeat that last part one more time.",
    "That sounds like a wonderful idea to me.",
    "I'm not sure I understand what you mean by that.",
    "The meeting has been rescheduled to Thursday morning.",
    "Could you please speak a little more slowly?",
    "I think we should take a short break and come back.",
]

# Phrases that work equally well spoken or sung — used for T2A scene TEXT fields
# where the model may generate speech, song, or either depending on the prompt.
_SINGABLE_PHRASES = [
    "Happy birthday to you",
    "Twinkle twinkle little star",
    "Row row row your boat, gently down the stream",
    "You are my sunshine, my only sunshine",
    "Jingle bells, jingle bells, jingle all the way",
    "Amazing grace, how sweet the sound",
    "Take me out to the ball game",
    "This little light of mine, I'm gonna let it shine",
    "She'll be coming round the mountain when she comes",
    "Oh when the saints go marching in",
    "Country roads, take me home",
    "If you're happy and you know it, clap your hands",
    "London bridge is falling down",
    "Mary had a little lamb, its fleece was white as snow",
    "Ring around the rosie, a pocket full of posies",
    "The wheels on the bus go round and round",
    "Old MacDonald had a farm, E-I-E-I-O",
    "My bonnie lies over the ocean",
    "Home home on the range, where the deer and the antelope play",
    "Somewhere over the rainbow, way up high",
]

# ── Specialized banks for SECONDARY text fields ──────────────────────────────
# A secondary textarea is rarely "just another prompt". Its label/placeholder
# usually says exactly what content it wants — lyrics, comma tags, an edit
# instruction, class labels, dialogue. Filling every one with the same speech
# phrase is why some models silently produced nonsense (or, for stricter
# validators, rejected the field). _classify_text_field() (JS, in
# _randomize_remaining_elements) matches the field's context text to one of
# these banks; unmatched fields fall back to speech/singable phrases as before.

# Song lyrics — for "lyrics", "verse", "chorus" fields (music/T2A models).
_LYRICS_PHRASES = [
    "City lights are calling out my name tonight\nI'm chasing shadows down these empty streets",
    "We were young and the world felt so alive\nDancing in the rain without a care",
    "Hold on to the memories we made\nEvery moment shining like the sun",
    "I hear the ocean singing me to sleep\nWaves are whispering secrets of the deep",
    "Rise up, rise up, the morning's on its way\nA brand new day is breaking through the grey",
    "Take my hand and we'll run through the fire\nNothing's gonna stop us now",
    "Fading photographs and old cassette tapes\nTaking me back to a simpler time",
    "Underneath the neon glow we come alive\nHearts beating loud into the night",
]

# Comma-separated tags/keywords — for "tags", "keywords", booru-style fields.
_TAGS_PHRASES = [
    "masterpiece, best quality, highly detailed, sharp focus, cinematic lighting",
    "portrait, soft light, bokeh, 85mm, professional photography, warm tones",
    "landscape, golden hour, dramatic sky, wide angle, vivid colors, high detail",
    "anime style, vibrant, clean lineart, dynamic pose, detailed background",
    "concept art, fantasy, atmospheric, painterly, intricate detail, epic scale",
    "studio lighting, product shot, minimal background, crisp, high resolution",
    "watercolor, soft palette, textured paper, gentle gradients, artistic",
    "cyberpunk, neon, rain, reflective surfaces, moody, futuristic city",
]

# Imperative edit / instruction phrases — for "instruction", "edit", "command",
# "describe the change" fields (instruction-tuned edit models).
_INSTRUCTION_PHRASES = [
    "Change the background to a serene mountain landscape at sunset",
    "Make the lighting warmer and add a soft golden glow",
    "Replace the sky with dramatic storm clouds",
    "Turn the daytime scene into a moody night setting",
    "Add gentle falling snow throughout the scene",
    "Convert the style to a vibrant watercolor painting",
    "Remove the background and place the subject on pure white",
    "Give the image a vintage film look with faded colors",
    "Make the colors more vivid and increase the contrast",
    "Add a reflection on the ground as if it just rained",
]

# Short class/label lists — for "labels", "classes", "objects to detect" fields
# (detection / segmentation / captioning models).
_LABELS_PHRASES = [
    "person, car, tree, building, sky",
    "dog, cat, bird, flower, grass",
    "face, eyes, hair, hands, clothing",
    "table, chair, cup, book, laptop",
    "mountain, river, cloud, road, bridge",
    "cake, plate, fork, glass, candle",
    "shirt, shoes, bag, hat, watch",
    "screen, keyboard, mouse, desk, lamp",
]
