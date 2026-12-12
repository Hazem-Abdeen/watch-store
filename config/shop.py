from oscar.config import Shop as OscarShop


class Shop(OscarShop):
    def ready(self):
        super().ready()
        from .password_reset import PasswordResetForm

        self.password_reset_form = PasswordResetForm
