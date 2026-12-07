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
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.availability_only:
            for name in ['num_in_stock', 'low_stock_threshold']:
                if name in self.fields:
                    self.fields[name].required = False
                    self.fields[name].disabled = True
                    self.fields[name].widget = forms.HiddenInput()
        else:
            self.fields.pop('is_available', None)

    class Meta(OscarStockRecordForm.Meta):
        fields = list(OscarStockRecordForm.Meta.fields)
        fields.insert(fields.index('price') + 1, 'regular_price')
        fields.append('is_available')
        help_texts = {
            'regular_price': 'Optional original price, in the same currency and tax basis as Price. '
                             'Shown crossed out only when higher than Price.',
        }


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
