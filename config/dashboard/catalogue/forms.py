from decimal import Decimal, ROUND_FLOOR
from typing import cast

from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.utils.translation import gettext_lazy as _
from oscar.apps.catalogue.abstract_models import AbstractCategory
from oscar.apps.dashboard.catalogue.forms import ProductImageForm as OscarProductImageForm
from oscar.apps.dashboard.catalogue.forms import ProductSearchForm as OscarProductSearchForm
from oscar.apps.dashboard.catalogue.forms import StockRecordForm as OscarStockRecordForm
from config.catalogue.product_images import FORMATS, check_bounds
from homepage.brands import brand_categories


class BrandChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return cast(AbstractCategory, obj).name


class ProductSearchForm(OscarProductSearchForm):
    sku = forms.CharField(max_length=128, required=False, label=_('SKU'))
    product_id = forms.IntegerField(
        min_value=1, max_value=9223372036854775807, required=False, label=_('Product ID'),
    )
    brand = BrandChoiceField(queryset=None, required=False, label=_('Brand'), empty_label=_('All brands'))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        brand = cast(BrandChoiceField, self.fields['brand'])
        brand.queryset = brand_categories().order_by('name', 'pk')


class StockRecordForm(OscarStockRecordForm):
    discount = forms.DecimalField(required=False, min_value=Decimal(0), max_digits=7,
                                  decimal_places=4, label='Discount (%)')
    presets = (0, 10, 15, 20, 25, 30, 35, 40, 50)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.requires_price = self.fields['price'].required
        self.fields['price'].required = False  # Can be calculated from the original.
        self.fields['price'].label = 'Selling price'
        self.fields['regular_price'].label = 'Original price'
        self.fields['price_currency'].label = 'Currency'
        self.initial['regular_price'] = max(
            (p for p in (self.instance.price, self.instance.regular_price) if p is not None),
            default=None,
        )
        for name in ('regular_price', 'price', 'discount'):
            self.fields[name].widget = forms.TextInput(attrs={'inputmode': 'decimal'})
        if self.instance.availability_only:
            for name in ['num_in_stock', 'low_stock_threshold']:
                if name in self.fields:
                    self.fields[name].required = False
                    self.fields[name].disabled = True
                    self.fields[name].widget = forms.HiddenInput()
        else:
            self.fields.pop('is_available', None)

    def clean(self):
        data = super().clean()
        original, selling = data.get('regular_price'), data.get('price')
        discount = data.get('discount')
        if self.errors.keys() & {'regular_price', 'price', 'discount'}:
            return data

        # Preserve inactive legacy references and precision on unrelated edits.
        if (self.instance.pk and discount is None and selling == self.instance.price
                and original == self.initial['regular_price']):
            data['regular_price'] = self.instance.regular_price
            return data

        if discount is not None:
            if discount >= 100:
                self.add_error('discount', 'Enter a discount below 100%.')
                return data
            if not original:
                self.add_error('regular_price', 'Enter a positive original price.')
                return data
            selling = discounted_price(original, discount)
        elif selling is None:
            selling = original

        if selling is None:
            if self.requires_price:
                self.add_error('price', 'Enter an original or selling price.')
        elif selling <= 0:
            self.add_error('price', 'Selling price must be positive. Reduce the discount or enter a manual price.')
        elif self.prefix or not self.instance.pk or 'discount' in self.data:
            # Unprefixed legacy edits can still post the raw reference field.
            if original is not None and selling > original:
                self.add_error('price', 'Selling price cannot exceed the original price.')
            elif selling == original:
                data['regular_price'] = None
        if 'price' not in self.errors:
            data['price'] = selling
        return data

    class Meta(OscarStockRecordForm.Meta):
        fields = list(OscarStockRecordForm.Meta.fields)
        fields.insert(fields.index('price') + 1, 'regular_price')
        fields.append('is_available')


def discounted_price(original, percentage):
    """Only automatic discounts are floored to whole dinars."""
    if not percentage:
        return original
    return (original * (100 - percentage) / 100).quantize(Decimal('1'), rounding=ROUND_FLOOR)


class ProductUploadField(forms.ImageField):
    def to_python(self, data):
        if isinstance(data, UploadedFile):
            try:
                check_bounds(data.size)
            except ValueError as exc:
                raise forms.ValidationError(str(exc)) from exc
        original = super().to_python(data)
        if original:
            # Django's ImageField attaches the verified Pillow header to the upload.
            image = getattr(original, 'image', None)
            if image is None or image.format not in FORMATS:
                raise forms.ValidationError(_('Supported image formats are %(formats)s.'),
                                            params={'formats': ', '.join(FORMATS)})
            try:
                check_bounds(original.size, image)
            except ValueError as exc:
                raise forms.ValidationError(str(exc)) from exc
        return original


class ProductImageForm(OscarProductImageForm):
    class Meta(OscarProductImageForm.Meta):
        field_classes = {'original': ProductUploadField}
