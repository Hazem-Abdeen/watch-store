from oscar.apps.catalogue.admin import *  # noqa: F401,F403


class CatalogueProductAdmin(ProductAdmin):
    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if obj and hasattr(obj, 'productcopy') and obj.productcopy.pending:
            return (*fields, 'is_public', 'structure', 'parent')
        return fields


admin.site.unregister(Product)
admin.site.register(Product, CatalogueProductAdmin)
