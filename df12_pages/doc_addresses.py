"""Derive where a documentation bundle is written and how it is linked.

A bundle's ``output_slug`` is its path beneath the output root, and it names
both a directory and a URL. The configuration loader accepts only slugs that
mean the same in each. This module turns that validated slug into the two
forms, so the generator and the docs hub cannot disagree about an address.

Example
-------
>>> from pathlib import Path
>>> bundle_dir(Path("public"), "docs/netsuke").as_posix()
'public/docs/netsuke'
>>> section_url("docs/netsuke", "introduction")
'/docs/netsuke/introduction.html'
"""

from __future__ import annotations

import typing as typ

if typ.TYPE_CHECKING:
    from pathlib import Path


def bundle_dir(output_root: Path, output_slug: str) -> Path:
    """Return the directory that holds a bundle's rendered sections.

    Parameters
    ----------
    output_root : Path
        Directory the site is written to.
    output_slug : str
        The bundle's validated path beneath that root.

    Returns
    -------
    Path
        The bundle's directory. It is not created.

    Examples
    --------
    >>> from pathlib import Path
    >>> bundle_dir(Path("public"), "docs/netsuke").as_posix()
    'public/docs/netsuke'
    """
    return output_root / output_slug


def section_url(output_slug: str, section_slug: str) -> str:
    """Return the site-absolute URL of one rendered section.

    Parameters
    ----------
    output_slug : str
        The bundle's validated path beneath the output root.
    section_slug : str
        The section's file name, without its ``.html`` extension.

    Returns
    -------
    str
        The URL path, starting with a slash.

    Examples
    --------
    >>> section_url("docs/netsuke", "introduction")
    '/docs/netsuke/introduction.html'
    """
    return f"/{output_slug}/{section_slug}.html"
