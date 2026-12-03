def test_notice_bar_buttons(qapp) -> None:
    from aas_editor.widgets.notice_bar import NoticeBar

    bar = NoticeBar("x.json could not be opened", ["Open tolerant", "Show problems"])
    clicked = []
    bar.actionClicked.connect(clicked.append)
    bar.buttons["Show problems"].click()
    assert clicked == ["Show problems"]
    closed = []
    bar.closed.connect(lambda: closed.append(True))
    bar.closeBtn.click()
    assert closed == [True]
