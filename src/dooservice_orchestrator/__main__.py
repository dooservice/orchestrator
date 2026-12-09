from __future__ import annotations

from dooservice_orchestrator.cli import OrchestratorCli


class OrchestratorMain:
    @staticmethod
    def main() -> None:
        OrchestratorCli().app()


if __name__ == "__main__":
    OrchestratorMain.main()
