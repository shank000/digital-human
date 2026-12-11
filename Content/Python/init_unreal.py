"""Runs automatically at editor startup: the Python plugin executes only this file on its own.

Adds the "数字人" menu and the toolbar "表情" button for testing facial expressions.
"""
import unreal

try:
    import digital_human_commands
    digital_human_commands.register()
except Exception as error:  # never block the editor from starting
    unreal.log_error("[DigitalHuman] expression menus not registered: {}".format(error))
