from django import forms
from django.forms import modelformset_factory

from .models import BrandPresentation, HomeHeroSlide, HomeHeroVideo
from .validators import MAX_HERO_VIDEO_BYTES


class HeroSlideForm(forms.ModelForm):
    class Meta:
        model = HomeHeroSlide
        fields = ['desktop_image', 'mobile_image', 'image_alt', 'title', 'subtitle',
                  'button_label', 'button_url', 'display_order', 'is_active']
        labels = {'button_url': 'Destination URL (optional)'}
        help_texts = {'button_url': 'When customers click the banner, they will be taken to this page. Leave blank to disable navigation. Prefer a store path such as /catalogue/.'}
        widgets = {'subtitle': forms.Textarea(attrs={'rows': 3})}


HeroSlideOrderFormSet = modelformset_factory(
    HomeHeroSlide, fields=['display_order', 'is_active'], extra=0,
    widgets={'display_order': forms.NumberInput(attrs={'class': 'form-control', 'style': 'width: 6rem'})},
)


class BrandLogoForm(forms.ModelForm):
    class Meta:
        model = BrandPresentation
        fields = ['logo', 'is_active']
        widgets = {'logo': forms.ClearableFileInput(attrs={'accept': '.png,.webp,.svg'})}


class HeroVideoForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['desktop_video'].required = not (self.instance.desktop_video or self.instance.bundled_video)

    class Meta:
        model = HomeHeroVideo
        fields = ['title', 'desktop_video', 'mobile_video', 'poster', 'display_order', 'is_active']
        labels = {'desktop_video': 'Main video', 'mobile_video': 'Mobile video (optional)'}
        widgets = {
            'desktop_video': forms.FileInput(attrs={'accept': '.mp4,video/mp4', 'data-max-bytes': MAX_HERO_VIDEO_BYTES}),
            'mobile_video': forms.ClearableFileInput(attrs={'accept': '.mp4,video/mp4', 'data-max-bytes': MAX_HERO_VIDEO_BYTES}),
        }
