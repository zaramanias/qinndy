"""Run with: python3 run_app.py (Streamlit 1.63.0)."""
from pathlib import Path
import sys
import streamlit
import persistent_auth


def main():
    # Этот файл — точка запуска сервера, а не страница Streamlit.
    # Проверяем до изменения фабрики сервера и аргументов процесса.
    from streamlit import runtime
    if runtime.exists():
        streamlit.error("Приложение запущено неверной командой. Остановите этот запуск (Ctrl+C в терминале), затем выполните команду ниже.")
        streamlit.code("python3 run_app.py", language="bash")
        return
    if streamlit.__version__ != '1.63.0':
        raise RuntimeError('Cookie integration requires Streamlit 1.63.0; verify integration before upgrading.')
    from streamlit.web.server.starlette import starlette_server
    from streamlit.web import cli
    factory = starlette_server.create_starlette_app
    def create_app(runtime):
        app = persistent_auth.with_local_proxy(factory(runtime))
        runtime._docagent_cookie_enabled = True
        return app
    starlette_server.create_starlette_app = create_app
    persistent_auth.ENABLED = True
    sys.argv = ['streamlit', 'run', str(Path(__file__).resolve().parent / 'agent_app.py'), *sys.argv[1:]]
    cli.main()


if __name__ == '__main__':
    main()
