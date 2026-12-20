import sys


def main() -> int:
    from . import app
    args = sys.argv[1:]
    if "--worker" in args:
        return app.run_worker()
    if "--no-supervisor" in args:      # for testing: run the app directly in this process
        return app.run_worker()
    return app.supervise()


if __name__ == "__main__":
    sys.exit(main())
