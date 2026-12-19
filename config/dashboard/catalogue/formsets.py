from oscar.apps.dashboard.catalogue.formsets import StockRecordFormSet as OscarStockRecordFormSet


class StockRecordFormSet(OscarStockRecordFormSet):
    def get_form_kwargs(self, index):
        kwargs = super().get_form_kwargs(index)
        # Oscar injects these only for indexed rows. Include the JS prototype.
        if index is None:
            kwargs.update(product_class=self.product_class, user=self.user)
        return kwargs
