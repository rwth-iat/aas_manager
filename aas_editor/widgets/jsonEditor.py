#  Copyright (C) 2025  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
import json

from PyQt6.Qsci import QsciLexer, QsciLexerJSON, QsciLexerXML, QsciScintilla
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QWidget
from basyx.aas.adapter.json import StrictAASFromJsonDecoder


def aasFromJson(text: str) -> object:
    """Strict: the tolerant decoder leaves out the children it cannot read.

    :raise ValueError with a message for the user"""
    try:
        return json.loads(text, cls=StrictAASFromJsonDecoder)
    except json.JSONDecodeError:
        raise
    except (KeyError, TypeError, ValueError, RecursionError,
            NotImplementedError) as e:  # missing or wrong fields, year 10000
        reason = str((e.args or [e])[0]).split(" >>> ")[0]  # after it comes the whole object
        raise ValueError(f"Not a valid AAS object: {reason}") from e


class JSONEditor(QsciScintilla):
    def __init__(self, parent: QWidget = None, lexer: QsciLexer = None) -> None:
        super().__init__(parent)
        # 1. Set the Lexer (Syntax Highlighting): JSON, or XML for repairing files
        self.lexer = lexer or QsciLexerJSON()
        #self.lexer.setDefaultFont(QFont("Consolas", 10))
        self.setLexer(self.lexer)

        # 2. Line Numbers (Margin 0)
        # We tell it to display numbers in the first margin
        self.setMarginType(0, QsciScintilla.MarginType.NumberMargin)
        self.setMarginWidth(0, "0000") # Initial width for 4 digits
        self.linesChanged.connect(self._fitLineNumbers)
        self.setMarginsForegroundColor(QColor("#888888"))

        # 3. Indentation & Tabs
        self.setTabWidth(2)
        self.setIndentationsUseTabs(False)
        self.setAutoIndent(True)

        # 4. Brace Matching
        self.setBraceMatching(QsciScintilla.BraceMatch.SloppyBraceMatch)

        # 5. Folding (Optional - allows collapsing objects)
        self.setFolding(QsciScintilla.FoldStyle.PlainFoldStyle)
        #self.setMarginWidth(1, 0)  # Hide marker margin if you don't want it

        # 6. Caret (Cursor) Color
        self.setCaretForegroundColor(QColor("white"))

        self.apply_dark_theme()

    def _fitLineNumbers(self) -> None:
        self.setMarginWidth(0, "0" * max(4, len(str(self.lines()))))

    def apply_dark_theme(self):
        # 1. Set Main Editor Colors
        self.setColor(QColor("#abb2bf"))  # Default Text Color (Light Grey)
        self.setPaper(QColor("#282c34"))  # Background Color (Dark Grey)
        self.setCaretForegroundColor(QColor("white"))  # Cursor Color
        self.setMatchedBraceBackgroundColor(QColor("#4b5263"))
        self.setMatchedBraceForegroundColor(QColor("white"))

        # 2. Set Margin (Line Number) Colors
        self.setMarginsBackgroundColor(QColor("#282c34"))
        self.setMarginsForegroundColor(QColor("#7f848e"))  # Line Number Color

        # 3. Configure Lexer Styles (JSON specific)
        # Get the lexer (assuming self.lexer is already set)
        lexer = self.lexer

        # Set default background for all styles to match editor
        lexer.setDefaultPaper(QColor("#282c34"))
        lexer.setDefaultColor(QColor("#abb2bf"))

        # Force dark background on every style slot (whitespace/Default/unclosed etc.)
        for _sid in range(20):
            lexer.setPaper(QColor("#282c34"), _sid)
            lexer.setColor(QColor("#abb2bf"), _sid)

        # Define a helper to keep code clean
        def set_style(style_id, color_hex, bold=False):
            color = QColor(color_hex)
            lexer.setColor(color, style_id)
            lexer.setPaper(QColor("#282c34"), style_id)  # Ensure background matches
            if bold:
                font = lexer.font(style_id)
                font.setBold(True)
                lexer.setFont(font, style_id)

        if isinstance(lexer, QsciLexerXML):
            set_style(QsciLexerXML.Tag, "#e06c75")
            set_style(QsciLexerXML.UnknownTag, "#e06c75")
            set_style(QsciLexerXML.XMLTagEnd, "#e06c75")
            set_style(QsciLexerXML.Attribute, "#d19a66")
            set_style(QsciLexerXML.HTMLDoubleQuotedString, "#98c379")
            set_style(QsciLexerXML.HTMLSingleQuotedString, "#98c379")
            set_style(QsciLexerXML.HTMLComment, "#7f848e")
            set_style(QsciLexerXML.XMLStart, "#56b6c2")
            set_style(QsciLexerXML.XMLEnd, "#56b6c2")
            set_style(QsciLexerXML.Entity, "#56b6c2")
            set_style(QsciLexerXML.CDATA, "#98c379")
            self.setFoldMarginColors(QColor("#282c34"), QColor("#282c34"))
            return

        # --- JSON Syntax Colors (VS Code / One Dark inspired) ---

        # Numbers (e.g. 123, 4.56) -> Orange/Dark Yellow
        set_style(QsciLexerJSON.Number, "#d19a66")

        # Strings (e.g. "value") -> Green
        set_style(QsciLexerJSON.String, "#98c379")

        # Property Names (e.g. "key": ) -> Red/Pink
        # Note: QScintilla's JSON lexer sometimes groups keys as 'String' or 'Property'.
        # usually, 'Property' is the key.
        set_style(QsciLexerJSON.Property, "#e06c75")

        # Keywords (true, false, null) -> Blue/Cyan
        set_style(QsciLexerJSON.Keyword, "#56b6c2", bold=True)

        # Operators ({ } [ ] : ,) -> Light Grey/White
        set_style(QsciLexerJSON.Operator, "#abb2bf")

        # Comments (if you allow comments in JSON5) -> Grey Italics
        set_style(QsciLexerJSON.CommentBlock, "#7f848e")
        set_style(QsciLexerJSON.CommentLine, "#7f848e")

        # 6. Set Folding Colors (optional, for dark mode visibility)
        # Background color for the folding margin
        self.setFoldMarginColors(QColor("#282c34"), QColor("#282c34"))
