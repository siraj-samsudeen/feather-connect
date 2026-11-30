"""The one error a mistake in flow code raises: what is wrong, where, and how to fix it (R1.10).

Its fields are those of a finding (#49 point 7: `code`, `where`, `message`, `fix`), so the
project commands (#52) print it as one unchanged. Declarations raise it when they are made, at
import; settings when their values are resolved; reading declarations when a module cannot be
imported. Never carries a secret's value.
"""


class FlowCodeError(Exception):
    """A mistake in flow code: `code` names its kind, `where` the declaration, `fix` what to do.

    `message` says what is wrong, as a sentence without its full stop; `fix` is one or two
    sentences, ending with one.
    """

    def __init__(self, code: str, where: str, message: str, fix: str) -> None:
        super().__init__(f"{where}: {message}. {fix}")
        self.code = code
        self.where = where
        self.message = message
        self.fix = fix
