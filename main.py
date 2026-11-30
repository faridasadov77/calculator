__version__ = "1.0.0"

from kivy.app import App
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.button import Button
from kivy.uix.textinput import TextInput
from kivy.uix.label import Label
from kivy.metrics import dp

from calculator import evaluate_expression


class CalculatorApp(App):
    def build(self):
        self.title = "Calculator"

        root = BoxLayout(
            orientation="vertical",
            padding=dp(12),
            spacing=dp(10)
        )

        root.add_widget(Label(
            text="SCIENTIFIC CALCULATOR",
            font_size="22sp",
            size_hint_y=0.12
        ))

        self.display = TextInput(
            hint_text="İşleminizi girin",
            font_size="27sp",
            multiline=False,
            size_hint_y=0.17
        )
        root.add_widget(self.display)

        buttons = [
            ["AC", "(", ")", "/"],
            ["7", "8", "9", "*"],
            ["4", "5", "6", "-"],
            ["1", "2", "3", "+"],
            ["0", ".", "**", "="],
            ["sqrt(", "sin(", "cos(", "tan("],
            ["log(", "ln(", "pi", "e"]
        ]

        grid = GridLayout(cols=4, spacing=dp(6))

        for row in buttons:
            for item in row:
                btn = Button(
                    text=item,
                    font_size="20sp"
                )
                btn.bind(on_release=self.press)
                grid.add_widget(btn)

        root.add_widget(grid)
        return root

    def press(self, instance):
        value = instance.text

        if value == "AC":
            self.display.text = ""

        elif value == "=":
            try:
                result = evaluate_expression(self.display.text)
                self.display.text = str(result)
            except (ValueError, ArithmeticError) as error:
                self.display.text = str(error)

        else:
            self.display.text += value


if __name__ == "__main__":
    CalculatorApp().run()
