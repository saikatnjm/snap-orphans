# Security

snap-orphans only reads snapd's API by itself. Every change goes through the official
`snap` command, run with `sudo`. It never asks for, reads or stores passwords.

If you find a way to make it remove something it shouldn't (a snap still in use, a protected
snap, an active revision), please report it privately with GitHub's
**Report a vulnerability** button (Security tab) rather than in a public issue.
