"""Alfred as a conversation agent, which can be picked for a voice assistant."""
from homeassistant.components import conversation
from homeassistant.const import MATCH_ALL
from homeassistant.helpers import intent

from .const import DOMAIN
from .listeners import NotRunning


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([AlfredAgent(entry)])


class AlfredAgent(conversation.ConversationEntity):
    _attr_name = "Alfred"
    _attr_supported_features = conversation.ConversationEntityFeature.CONTROL

    def __init__(self, entry) -> None:
        self._attr_unique_id = entry.entry_id

    @property
    def supported_languages(self):
        return MATCH_ALL

    async def _async_handle_message(self, user_input, chat_log):
        response = intent.IntentResponse(language=user_input.language)
        expects_reply = False
        try:
            answer = await self.hass.data[DOMAIN].ask({
                "text": user_input.text,
                "conversation_id": chat_log.conversation_id,
                # Who is signed in where they speak, or None, such as for a voice speaker
                "user_id": user_input.context.user_id,
            })
        except NotRunning:
            text = "Alfred isn't connected. Check that the Alfred app is running."
            response.async_set_error(intent.IntentResponseErrorCode.FAILED_TO_HANDLE, text)
        except TimeoutError:
            text = "Alfred took too long to answer."
            response.async_set_error(intent.IntentResponseErrorCode.FAILED_TO_HANDLE, text)
        else:
            text, expects_reply = answer["text"], answer["expects_reply"]
            response.async_set_speech(text)
        chat_log.async_add_assistant_content_without_tools(
            conversation.AssistantContent(agent_id=user_input.agent_id, content=text))
        return conversation.ConversationResult(
            response=response, conversation_id=chat_log.conversation_id, continue_conversation=expects_reply)
