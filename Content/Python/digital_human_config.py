"""The one place that names the character that metahuman_pipeline.py builds.

Engine presets live under /MetaHumanCharacter/Optional/Presets. To change the digital human, set
PRESET here and re-run metahuman_pipeline.py: it copies the preset, rigs and textures it in the Epic
cloud, assembles it and puts it on the stage. The previous character's assets stay in the project.
"""
# East Asian engine presets, from the thumbnails stored in the preset assets:
#   Aera     young woman, chin-length bob          <- current
#   Tuya     woman, wavy shoulder-length hair
#   Aoi      middle-aged man, beard and top-knot
#   Bo       heavyset man
#   Sook-ja  elderly woman
PRESET = "Aera"  # or None for a blank base character
CHARACTER_NAME = "MH_" + (PRESET or "Prototype")
CHARACTER_BLUEPRINT = "/Game/MetaHumans/{}/BP_{}".format(CHARACTER_NAME, CHARACTER_NAME)
