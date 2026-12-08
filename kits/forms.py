from django import forms

from .models import ManualKit
from .servicios import MAXIMO_POR_LOTE


class LoteForm(forms.Form):
    nombre = forms.CharField(
        label='Nombre del lote', max_length=120,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'La Araucana · noviembre 2026'}),
        help_text='Para reconocerlo después. No lo ve el cliente.')
    cantidad = forms.IntegerField(
        label='¿Cuántos códigos?', min_value=1, max_value=MAXIMO_POR_LOTE, initial=100,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'style': 'max-width:160px'}),
        help_text=f'Uno por kit. Hasta {MAXIMO_POR_LOTE} por lote; si se acaban, haces otro lote.')


class CorreoForm(forms.Form):
    email = forms.EmailField(label='Correo nuevo',
                             widget=forms.EmailInput(attrs={'class': 'form-control form-control-sm'}))


class ManualForm(forms.ModelForm):
    class Meta:
        model = ManualKit
        fields = ['numero', 'titulo', 'pdf', 'portada', 'orden', 'activo']
        widgets = {
            'numero': forms.TextInput(attrs={'class': 'form-control', 'style': 'max-width:140px'}),
            'titulo': forms.TextInput(attrs={'class': 'form-control'}),
            'pdf': forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'application/pdf'}),
            'portada': forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/jpeg,image/png,image/webp'}),
            'orden': forms.NumberInput(attrs={'class': 'form-control', 'style': 'max-width:140px'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
        help_texts = {
            'orden': 'Los más chicos van primero en la lista del cliente.',
        }

    def clean(self):
        datos = super().clean()
        if datos.get('activo') and not (datos.get('pdf') or (self.instance.pk and self.instance.pdf)):
            self.add_error('pdf', 'Sube el PDF, o deja el manual sin visible mientras tanto.')
        return datos


class LoteCuponesForm(forms.Form):
    nombre = forms.CharField(
        label='Nombre del lote', max_length=120,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'La Araucana · diciembre 2026'}),
        help_text='Para reconocerlo después. No lo ve el cliente.')
    cantidad = forms.IntegerField(
        label='¿Cuántos cupones?', min_value=1, max_value=MAXIMO_POR_LOTE, initial=100,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'style': 'max-width:160px'}),
        help_text=f'Uno por persona: cada cupón sirve para una sola compra. Hasta {MAXIMO_POR_LOTE} por lote.')
    producto = forms.ModelChoiceField(
        label='Producto', queryset=None, empty_label=None,
        widget=forms.Select(attrs={'class': 'form-select', 'style': 'max-width:360px'}),
        help_text='El kit del convenio que se compra con estos cupones.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from catalog.models import Product
        self.fields['producto'].queryset = Product.objects.filter(solo_convenio=True).order_by('name')
