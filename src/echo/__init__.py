"""E.C.H.O. - Enhanced Computer Helping Operator.

Package layout (each layer depends only on the ones below it):

    channels/   how Echo hears and talks (voice or console)
    speech/     microphone capture, speech-to-text and text-to-speech providers
    brain/      turns a conversation into a reply (rules, cloud LLM, fallbacks)
    skills/     actions Echo can take, exposed to the brain as tools
    core/       conversation memory, safety policy, tool executor, main loop
    agent/      (future) autonomous on-screen agent built on skills + safety
"""

__version__ = "0.3.0"
