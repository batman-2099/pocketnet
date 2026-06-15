from pocketnet.app import PocketNetApp


def test_main_menu_items_are_alphabetical():
    app = PocketNetApp(stdscr=object())
    labels = [label for label, _action in app.menu]
    assert labels == sorted(labels, key=str.casefold)
