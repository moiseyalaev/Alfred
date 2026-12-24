"""An engine that takes the same audio as Home Assistant Cloud and always hears the same sentence."""
from homeassistant.components import stt


async def async_get_engine(hass, config, discovery_info=None):
    return VirtualSpeech()


class VirtualSpeech(stt.Provider):
    supported_languages = ["en-US"]
    supported_formats = [stt.AudioFormats.WAV]
    supported_codecs = [stt.AudioCodecs.PCM]
    supported_bit_rates = [stt.AudioBitRates.BITRATE_16]
    supported_sample_rates = [stt.AudioSampleRates.SAMPLERATE_16000]
    supported_channels = [stt.AudioChannels.CHANNEL_MONO]

    async def async_process_audio_stream(self, metadata, stream):
        loud = False
        async for chunk in stream:
            loud = loud or any(chunk)
        if not loud:
            return stt.SpeechResult(None, stt.SpeechResultState.ERROR)
        return stt.SpeechResult("turn off the desk lamp", stt.SpeechResultState.SUCCESS)
