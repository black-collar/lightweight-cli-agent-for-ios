from setuptools import setup, find_packages

setup(
    name="cli-agent",
    version="1.5.0",
    description="A full-fledged agentic CLI supporting OpenAI and Anthropic providers, "
                 "plan/build modes, provider/model switching, and a pluggable skills system.",
    packages=find_packages(exclude=["tests", "tests.*"]),
    python_requires=">=3.10",
    install_requires=[
        "rich>=13.0.0",
        "typer>=0.12.0",
    ],
    entry_points={
        "console_scripts": [
            "cli-agent=cli_agent.cli:entrypoint",
        ],
    },
)
