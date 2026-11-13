import typer
from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown
from hardware_agent.agent import LinuxHardwareAgent

app = typer.Typer(help="Local Linux Hardware Q&A Assistant")
console = Console()

@app.command()
def chat(
    model: str = typer.Option("qwen2.5:7b", help="Local Ollama model or OpenAI model name"),
    base_url: str = typer.Option("http://localhost:11434/v1", help="LLM API endpoint URL"),
):
    agent = LinuxHardwareAgent(model=model, base_url=base_url)

    console.print(
        Panel.fit(
            f"[bold cyan]Local Linux Hardware Q&A Assistant[/bold cyan]\n"
            f"Model: [green]{model}[/green] | Endpoint: [dim]{base_url}[/dim]\n"
            f"Type [bold]exit[/bold] or [bold]quit[/bold] to leave.",
            border_style="cyan",
        )
    )

    while True:
        try:
            user_input = console.input("\n[bold yellow]You > [/bold yellow]").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\n[dim]Exiting hardware assistant.[/dim]")
            break

        if not user_input:
            continue
        if user_input.lower() in {"exit", "quit"}:
            break

        with console.status("[cyan]Inspecting system hardware safely...[/cyan]", spinner="dots"):
            try:
                answer = agent.ask(user_input)
            except Exception as exc:
                console.print(f"[bold red]Error:[/bold red] {exc}")
                continue

        console.print(Panel(Markdown(answer), title="Hardware Assistant", border_style="green"))

if __name__ == "__main__":
    app()