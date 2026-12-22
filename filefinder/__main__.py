import sys


def main() -> int:
    from . import app
    args = sys.argv[1:]
    if "--install-service" in args or "--remove-service" in args:  # 0.1.6: run elevated from Settings
        from . import usn_service
        return usn_service.cli_install(args) if "--install-service" in args else usn_service.cli_remove(args)
    if "--worker" in args:
        return app.run_worker()
    if "--no-supervisor" in args:      # for testing: run the app directly in this process
        return app.run_worker()
    return app.supervise()


if __name__ == "__main__":
    sys.exit(main())
