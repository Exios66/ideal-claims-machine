"""Mail that is not a claim file: the ``other`` bin's documents (and, with stack 13, typed
correspondence). Each stream generates matters of one or a few related documents, labelled by
construction against their class's spec (``icm.classes``), and exported in the mailroom row
format beside the claims."""

from .matter import MailDocument, MailMatter

__all__ = ["MailDocument", "MailMatter"]
