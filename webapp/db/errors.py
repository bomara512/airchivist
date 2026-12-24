class TagActionError(ValueError):
    """An action that can't be done. The message is written for the user."""


class TagNameTaken(TagActionError):
    """The name is already a Tag, so the caller may want to offer merging into it."""

    def __init__(self, name: str, tag_id: int) -> None:
        super().__init__(f"“{name}” is already a Tag")
        self.tag_id = tag_id
