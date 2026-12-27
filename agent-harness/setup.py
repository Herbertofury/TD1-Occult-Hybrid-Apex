"""Install the optional developer and agent interfaces locally."""

from setuptools import find_namespace_packages, setup

setup(
    name="cli-anything-sims4",
    version="1.0.0",
    python_requires=">=3.13",
    packages=find_namespace_packages(include=["cli_anything.*"], exclude=["*.tests", "*.tests.*"]),
    package_data={"cli_anything.sims4": [
        "skills/*.md", "*.pyi", "py.typed", "vendor_notices/cli_anything/PROVENANCE.json",
    ]},
    # Third-party utility terms only; do not relicense the harness as a whole.
    license_files=[
        "cli_anything/sims4/vendor_notices/cli_anything/LICENSE.txt",
        "cli_anything/sims4/vendor_notices/cli_anything/ATTRIBUTION.md",
    ],
    install_requires=[
        "click>=8.2,<9", "prompt-toolkit>=3,<4", "pydantic>=2.10,<3",
        "mcp>=2.3,<3", "Pillow>=12.2,<14",
    ],
    entry_points={"console_scripts": [
        "cli-anything-sims4=cli_anything.sims4.sims4_cli:main",
        "sims4-mcp=cli_anything.sims4.sims4_cli:mcp_entry",
    ]},
)
