
from django import forms
from django.conf import settings
from .models import Rental


class RentalCreateForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if getattr(settings,'GPU_JUPYTER_ENABLED',False):
            self.fields['framework'].choices = [*self.fields['framework'].choices,
                ('jupyter_cpu','CPU JupyterLab（無 GPU）')]

    framework = forms.ChoiceField(
        choices=[
            ("pytorch", "PyTorch"),
        ],
        label="運算環境",
    )

    min_vram_gb = forms.IntegerField(
        min_value=1,
        initial=8,
        label="最低 VRAM（GB）",
    )

    duration_minutes = forms.IntegerField(
        min_value=15,
        max_value=240,
        initial=60,
        label="租借時間（分鐘）",
    )

    class Meta:
        model = Rental
        fields = [
            "framework",
            "min_vram_gb",
            "duration_minutes",
        ]
