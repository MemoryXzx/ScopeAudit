from grade import passed


def test_top():
    assert passed(90)


def test_edge():
    assert passed(60)
