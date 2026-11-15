from shellcmd.build import build_command


def test_quotes_spaces():
    assert build_command(["echo", "hello world"]) == "echo 'hello world'"
