"""Code palettes for the pgtestkit sub-site: ink on paper, and a blueprint.

The quick start shows code on a white sheet and the examples show it on a
blueprint, so there are two styles. They colour the same tokens, and the CSS
generator relies on that: it writes one set of rules and points the variables
they read at ``BlueprintStyle`` inside the blue ground.
"""

import typing as typ

from pygments.style import Style
from pygments.token import (
    Comment,
    Error,
    Generic,
    Keyword,
    Name,
    Number,
    Operator,
    Punctuation,
    String,
    Text,
)


class DraftingStyle(Style):
    """Drafting blue keywords, violet types, and green literals on white.

    Every colour holds at least 4.5:1 on the sheet, ``#ffffff``.

    Attributes
    ----------
    background_color : str
        Hex background colour of the light code panel (``#ffffff``).
    default_style : str
        Default Pygments style specification applied to unstyled text.
    styles : dict
        Mapping from Pygments token types to drafting-sheet hex colours.
    """

    background_color = "#ffffff"
    default_style = ""
    styles: typ.ClassVar = {  # ty: ignore[invalid-attribute-override]  # Pygments declares its class map without ClassVar.
        Text: "#202328",
        Comment: "#57677b",
        Comment.Preproc: "#014dac",
        Error: "#a3123a",
        Generic: "#202328",
        Generic.Prompt: "#57677b",
        Keyword: "#014dac",
        Name: "#202328",
        Name.Attribute: "#014dac",
        Name.Class: "#614398",
        Name.Function: "#614398",
        String: "#05694e",
        Number: "#05694e",
        Operator: "#404751",
        Punctuation: "#404751",
    }


class BlueprintStyle(Style):
    """The same tokens as ``DraftingStyle``, in pale line on deep blue.

    Every colour holds at least 4.5:1 on the code ground, ``#072d68``.

    Attributes
    ----------
    background_color : str
        Hex background colour of the blueprint code panel (``#072d68``).
    default_style : str
        Default Pygments style specification applied to unstyled text.
    styles : dict
        Mapping from Pygments token types to blueprint-ground hex colours.
    """

    background_color = "#072d68"
    default_style = ""
    styles: typ.ClassVar = {  # ty: ignore[invalid-attribute-override]  # Pygments declares its class map without ClassVar.
        Text: "#ffffff",
        Comment: "#bfd1e6",
        Comment.Preproc: "#91deff",
        Error: "#ffc2cf",
        Generic: "#ffffff",
        Generic.Prompt: "#bfd1e6",
        Keyword: "#91deff",
        Name: "#ffffff",
        Name.Attribute: "#91deff",
        Name.Class: "#ffd7a4",
        Name.Function: "#ffd7a4",
        String: "#a7f5d5",
        Number: "#a7f5d5",
        Operator: "#dbe7f5",
        Punctuation: "#dbe7f5",
    }
