def pytest_addoption(parser):
    parser.addoption("--robust", action="store_true", default=False,
                     help="run the full robustness sweep (many seeds and stress variants, about 30 minutes)")


def pytest_configure(config):
    config.addinivalue_line("markers", "robust: part of the full robustness sweep (run with --robust)")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--robust"):
        return
    import pytest
    skip = pytest.mark.skip(reason="full robustness sweep: run with --robust")
    for item in items:
        if "robust" in item.keywords:
            item.add_marker(skip)
