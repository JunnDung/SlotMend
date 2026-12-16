"""Local-only chat monitoring (clipboard & local file/screenshot folder watcher) for SlotMend."""

from slotmend.watcher.chat_watcher import LocalChatWatcher, looks_like_scheduling_chat

__all__ = ["LocalChatWatcher", "looks_like_scheduling_chat"]
