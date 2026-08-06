from setuptools import setup, find_packages

setup(
    name="ioscode",
    version="2.0.0",
    description="A lightweight agentic coding CLI for iPhone/iPad (iSH) and desktop. "
                 "Pure-stdlib HTTP providers, plan/build modes, BM25 codebase search, "
                 "subagents, git tools, skills, and long-term memory.",
    packages=find_packages(exclude=["tests", "tests.*"]),
    python_requires=">=3.10",
    install_requires=[
        "rich>=13.0.0",
        "typer>=0.12.0",
    ],
    entry_points={
        "console_scripts": [
            "ioscode=ioscode.cli:entrypoint",
        ],
    },
)
