import QtQuick
import qs.Commons
import qs.Commons as Commons

// Every piece of text in this plugin goes through here: never rich text.
Text {
    textFormat: Text.PlainText
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    color: Commons.Color.popups.text
    wrapMode: Text.Wrap
}
