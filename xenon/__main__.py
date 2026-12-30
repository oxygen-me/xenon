import sys
from xenon.application.bootstrap import XenonApplication


def main() -> int:
    application = XenonApplication(sys.argv)
    return application.run()

if __name__ == "__main__":
    raise SystemExit(main())