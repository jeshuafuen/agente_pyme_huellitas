"""Formularios del panel de la dueña."""
from django import forms

from .models import DIAS_SEMANA, Configuracion


class ConfiguracionForm(forms.ModelForm):
    """Muestra los días de atención como casillas en vez de '0,1,2,3,4,5'."""

    dias = forms.MultipleChoiceField(
        label="Días de atención",
        choices=[(str(i), d.capitalize()) for i, d in enumerate(DIAS_SEMANA)],
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = Configuracion
        exclude = ["dias_atencion"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["dias"].initial = [str(d) for d in self.instance.dias_lista()]

    def clean(self):
        datos = super().clean()
        self.instance.dias_atencion = ",".join(sorted(datos.get("dias", [])))
        return datos


class ImportarInventarioForm(forms.Form):
    archivo = forms.FileField(
        label="Archivo de inventario (.xlsx o .csv)",
        help_text="Columnas: nombre, categoria, precio, talla, stock, impermeable (opcional), descripcion (opcional).",
    )

    def clean_archivo(self):
        archivo = self.cleaned_data["archivo"]
        if not archivo.name.lower().endswith((".xlsx", ".xlsm", ".xls", ".csv")):
            raise forms.ValidationError("Sube un archivo Excel (.xlsx) o CSV.")
        if archivo.size > 5 * 1024 * 1024:
            raise forms.ValidationError("El archivo supera los 5 MB.")
        return archivo


class RangoFechasForm(forms.Form):
    desde = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    hasta = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def clean(self):
        datos = super().clean()
        if datos.get("desde") and datos.get("hasta") and datos["desde"] > datos["hasta"]:
            raise forms.ValidationError("La fecha «desde» debe ser anterior a «hasta».")
        return datos
