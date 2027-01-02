"""Explicit per-invocation consent for replacing reviewed destinations."""

import sys

from xenon.cli.presentation import terminal_text
from xenon.shared.errors import OperationCancelledError, ValidationError
from xenon.shared.tasks.destinations import DestinationClaim


def confirm_replacements(claims: tuple[DestinationClaim, ...], *, overwrite: bool, yes: bool) -> None:
    """Default to no; never read piped stdin as implicit interactive consent."""
    if yes and not overwrite:
        raise ValidationError("--yes requires --overwrite.")
    existing = tuple(claim for claim in claims if claim.file_signature is not None)
    if not existing:
        return
    if not overwrite:
        raise ValidationError(f"Output already exists: {existing[0].canonical}. Use --overwrite to review replacement.")

    # Display every reviewed destination, including in script mode. The
    # claim snapshots, not a subsequent scan, define the authorized set.
    print(f"The following {len(existing)} existing file(s) will be replaced on success:",
          file=sys.stderr, flush=True)
    for claim in existing:
        print(f"  {terminal_text(claim.canonical)}", file=sys.stderr, flush=True)

    if yes:
        print("Replacement explicitly confirmed by --overwrite --yes.", file=sys.stderr, flush=True)
    else:
        if not sys.stdin.isatty() or not sys.stderr.isatty():
            raise ValidationError("Interactive overwrite confirmation requires a terminal. For scripts, use --overwrite --yes.")
        print("Replace these files? [y/N] ", end="", file=sys.stderr, flush=True)
        if sys.stdin.readline().strip().casefold() not in {"y", "yes"}:
            raise OperationCancelledError("Replacement declined.")
    # A file may have changed while the operator reviewed the prompt.
    for claim in claims:
        claim.verify()
