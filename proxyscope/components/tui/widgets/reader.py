from difflib import SequenceMatcher

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Static


class ReadingPane(VerticalScroll):
    """Keyboard reader that anchors refreshes to retained, wrapped text."""

    BINDINGS = [Binding("escape", "navigation", "Navigation", show=False)]

    def __init__(self, content_id: str) -> None:
        super().__init__(id=f"{content_id}-scroll", classes="pane reading-pane")
        self._content_id = content_id
        self._text = ""

    def compose(self) -> ComposeResult:
        yield Static(id=self._content_id, markup=False)

    def action_navigation(self) -> None:
        self.app.query_one("ContentTabs").focus()

    def update_text(self, text: str) -> None:
        if text == self._text:
            return
        offset = int(self.scroll_y)
        target = offset
        if offset:
            width = max(1, self.scrollable_content_region.width)
            old_lines = [line.plain for line in Text(self._text).wrap(self.app.console, width)]
            new_lines = [line.plain for line in Text(text).wrap(self.app.console, width)]
            # Match retained text rather than row numbers when history prepends or evicts.
            for block in SequenceMatcher(a=old_lines, b=new_lines, autojunk=False).get_matching_blocks():
                if block.a <= offset < block.a + block.size:
                    target = block.b + offset - block.a
                    break
        self._text = text
        self.query_one(Static).update(Text(text))
        self.call_after_refresh(self.scroll_to, y=target, animate=False, immediate=True)
