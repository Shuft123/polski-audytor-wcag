"""`python -m audytor.ai FOLDER...` – ocena altów migawek;
`python -m audytor.ai ewaluacja PLIK.jsonl` – ewaluacja altów (F9);
`python -m audytor.ai ewaluacja-linkow PLIK.jsonl` – ewaluacja celu linków (F10);
`python -m audytor.ai sprawdz` – test połączenia z modelem."""

import sys

if len(sys.argv) > 1 and sys.argv[1] == "ewaluacja":
    from .ewaluacja import main

    sys.exit(main(sys.argv[2:]))

if len(sys.argv) > 1 and sys.argv[1] == "ewaluacja-linkow":
    from .ewaluacja_linkow import main

    sys.exit(main(sys.argv[2:]))

if len(sys.argv) > 1 and sys.argv[1] == "sprawdz":
    from .sprawdz import main

    sys.exit(main(sys.argv[2:]))

from .cli import main

sys.exit(main())
