# Permanent legacy compatibility policy

Xenon supports direct upgrades across release gaps. The identity migration
introduced in 1.1.2 is a permanent part of the product's deployment and
startup contract, not a temporary patch that can be removed once 1.1.2
is no longer current.

## Installer

Every future machine-wide installer recognizes the supported legacy
registered installation and executable layout, regardless of the version
being installed or the version previously installed. Preserve the stable
Inno AppId, migrate the program layout and owned integration safely, retain
custom destinations and shortcut preferences, and do not create parallel
installed applications. The 1.1.2
[migration design](../versions/1.1/migration-1.1.2.md) defines the original
layout and transition. Do not retire the legacy discovery constants or
installer upgrade path based on release age. A relocated default
installation retains its original Inno uninstall log location and recorded
runtime files until uninstall. Every future installer must retain that
ownership location and append to the log; the active executable and
shortcuts use the canonical location. Never remove that directory by name
or invoke the old uninstaller as a second cleanup operation.

## Application startup

At each normal launch, before creating/opening the application profile,
databases, sessions or managed tools, inspect the known canonical and
legacy per-user roots. On Windows these are resolved through platformdirs
under the existing oxygen-me author namespace. Detect the legacy
`xenon-122` root even if the current version is far newer than 1.1.2.
This includes existing accounts that have not launched Xenon since the
old layout and accounts that were absent when the machine-wide installer
ran.

Migration is a stateful, idempotent operation. It is not conditioned on
the product VERSION being 1.1.2, a previous version value, a release
date, or a special command-line switch. Keep permanent discovery and
migration steps identified by storage layout or schema, with persistent
completion evidence. Use the migration plan's ownership/locking,
validation, recovery and conflict rules. A completed canonical profile
must not be overwritten by a legacy backup; failure must not silently
initialize an empty profile.

Any future storage-schema changes must chain from supported earlier
schemas after the applicable identity migration, without assuming users
ran each intermediate release. Keep the compatibility runner and
migration fixtures when reorganizing startup code. A profile already
in the canonical layout should take the inexpensive normal path.

## Release gates

Retain automated fixtures for a pre-migration profile and installed
layout; exercise them against future releases. Test direct upgrades from
the published pre-migration machine-wide installer whenever startup,
installer behavior, persistence or paths change. Include a dormant
standard-user profile, successful repeat launch, partial migration,
and both independent roots existing. The
[common Windows release checklist](../../packaging/windows/RELEASE_CHECKLIST.md)
carries these gates beyond the 1.1 series.

## Limits of backwards compatibility

The product cannot retroactively change older binaries or their update
policy. Clients predating the 1.1.1 bridge may need to obtain a newer
installer manually from the official repository. That does not require
installing 1.1.1 or 1.1.2 first: the later installer and first-run migration
must still handle the supported legacy layout. Arbitrary downgrades
after a migration and the old per-user development installer are not
automatic downgrade/privilege-scope migration contracts.

The old repository name, stable application/manifest identifiers and
historical release files remain compatibility or historical references.
Do not introduce a time-based cutoff, remove the legacy migration
because of version age, or change the stable release key as part of
branding cleanup. Any future intentional change to these guarantees
requires explicit review, not incidental deletion during a refactor.
