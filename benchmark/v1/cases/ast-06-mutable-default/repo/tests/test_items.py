from todo.items import add_item


def test_independent_calls():
    assert add_item("a") == ["a"]
    assert add_item("b") == ["b"]


def test_existing_list():
    assert add_item("c", ["x"]) == ["x", "c"]
