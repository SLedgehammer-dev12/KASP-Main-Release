from dataclasses import dataclass, field
import logging
import re
from kasp.security import (
    PermissionManager,
    check_lockout,
    generate_initial_admin_password,
    generate_recovery_key,
    hash_password,
    normalize_recovery_key,
    normalize_security_answer,
    record_attempt,
    reset_lockout_state,
    verify_password,
)

logger = logging.getLogger(__name__)

_DUMMY_HASH = hash_password("kasp-dummy-timing-guard")

LAST_ADMIN_ERROR = "Son etkin yönetici silinemez, pasife alınamaz veya rolü değiştirilemez."

DEFAULT_SECURITY_QUESTIONS = [
    "İlk evcil hayvanınızın adı nedir?",
    "Doğduğunuz şehir neresidir?",
    "İlk çalıştığınız şirketin adı nedir?",
    "En sevdiğiniz bilim insanı veya mühendis kimdir?",
    "İlkokul öğretmeninizin soyadı nedir?",
]


def validate_password_policy(password: str) -> str | None:
    """Şifre politikasını doğrular. Hata mesajı dönerse geçersizdir, None ise geçerlidir."""
    if not password or not isinstance(password, str):
        return "Şifre boş olamaz."
    if len(password) < 8:
        return "Şifre en az 8 karakter olmalıdır."
    if not re.search(r"[A-Z]", password):
        return "Şifre en az bir büyük harf içermelidir."
    if not re.search(r"[a-z]", password):
        return "Şifre en az bir küçük harf içermelidir."
    if not re.search(r"\d", password):
        return "Şifre en az bir rakam içermelidir."
    return None


@dataclass
class User:
    id: int
    username: str
    role: str = "user"
    full_name: str = ""
    email: str = ""
    is_active: bool = True
    must_change_password: bool = False
    created_at: str = ""
    last_login: str = ""
    security_question: str = ""
    has_security_answer: bool = False
    has_recovery_key: bool = False


def user_from_dict(user_dict: dict) -> User:
    """DB satırından User nesnesi üretir (kimlik doğrulama ve jeton yolları ortak)."""
    return User(
        id=user_dict["id"],
        username=user_dict["username"],
        role=user_dict.get("role", "user"),
        full_name=user_dict.get("full_name", ""),
        email=user_dict.get("email", ""),
        is_active=bool(user_dict.get("is_active", 1)),
        must_change_password=bool(user_dict.get("must_change_password", 0)),
        created_at=user_dict.get("created_at", ""),
        last_login=user_dict.get("last_login", ""),
        security_question=user_dict.get("security_question", "") or "",
        has_security_answer=bool(user_dict.get("security_answer_hash")),
        has_recovery_key=bool(user_dict.get("recovery_key_hash")),
    )


def ensure_initial_admin(db) -> str | None:
    """İlk kurulumda rastgele tek seferlik admin parolası üretir.

    Var olan kurulumlara dokunmaz. Özellikle `must_change_password` bayrağını
    her açılışta yeniden açmaz; aksi halde şifresini değiştiren kullanıcı her
    girişte zorunlu değişiklik ekranıyla karşılaşır.
    """
    if not db._is_users_table_empty():
        return None
    password = generate_initial_admin_password()
    db.create_default_admin(hash_password(password))
    return password


def create_first_admin(db, password: str) -> str | None:
    """Boş kurulumda, şifresini kullanıcının seçtiği ilk yöneticiyi oluşturur. Hata mesajı veya None döner."""
    pw_error = validate_password_policy(password)
    if pw_error:
        return pw_error
    password_hash = hash_password(password)
    db.create_default_admin(password_hash)
    admin = db.get_user_by_username("admin")
    if not admin or admin["password_hash"] != password_hash:
        return "İlk yönetici oluşturulamadı."
    db.update_user(admin["id"], must_change_password=0)
    return None


class UserManager:
    def __init__(self, db):
        self.db = db

    def authenticate(self, username: str, password: str):
        clean_user = str(username or "").strip()
        if not clean_user:
            verify_password(password or "", _DUMMY_HASH)
            logger.info("Auth basarisiz: Kullanici adi bos.")
            return None
        user_dict = self.db.get_user_by_username(clean_user)
        if not user_dict:
            verify_password(password or "", _DUMMY_HASH)
            logger.info(f"Auth basarisiz: '{clean_user}' kullanici adi bulunamadi.")
            return None
        if not user_dict.get("is_active", 1):
            verify_password(password or "", _DUMMY_HASH)
            logger.info(f"Auth basarisiz: '{clean_user}' hesabi pasif.")
            return None
        stored_hash = user_dict.get("password_hash", "")
        if not stored_hash:
            verify_password(password or "", _DUMMY_HASH)
            logger.warning(f"Auth basarisiz: '{clean_user}' hash degiskeni bos.")
            return None
        if not verify_password(password or "", stored_hash):
            logger.info(f"Auth basarisiz: '{clean_user}' icin hatali sifre.")
            return None
        self.db.update_user_login(user_dict["id"])
        user_dict = self.db.get_user_by_username(clean_user)
        if not user_dict:
            return None
        return user_from_dict(user_dict)

    def create_user(self, username, password, role="user", full_name="", email=""):
        clean_user = str(username or "").strip()
        if not clean_user or not password:
            return None, "Kullanici adi ve sifre zorunludur."
        pw_error = validate_password_policy(password)
        if pw_error:
            return None, pw_error
        if role not in PermissionManager.ROLES:
            return None, "Geçersiz kullanıcı rolü."
        if self.db.get_user_by_username(clean_user):
            return None, f"'{clean_user}' kullanici adi zaten kayitli."
        password_hash = hash_password(password)
        user_id = self.db.create_user(clean_user, password_hash, role, full_name, email)
        if user_id is None:
            return None, "Kullanici olusturulamadi (benzersiz olmayan kullanici adi)."
        logger.info(f"Kullanici olusturuldu: {clean_user} (rol: {role})")
        return User(id=user_id, username=clean_user, role=role, full_name=full_name, email=email), None

    def list_users(self):
        users = self.db.get_all_users()
        return [User(
            id=u["id"], username=u["username"], role=u.get("role", "user"),
            full_name=u.get("full_name", ""), email=u.get("email", ""),
            is_active=bool(u.get("is_active", 1)),
            must_change_password=bool(u.get("must_change_password", 0)),
            created_at=u.get("created_at", ""), last_login=u.get("last_login", ""),
            security_question=u.get("security_question", "") or "",
            has_security_answer=bool(u.get("security_answer_hash")),
            has_recovery_key=bool(u.get("recovery_key_hash")),
        ) for u in users]

    def is_last_admin(self, user_id) -> bool:
        """Kullanıcı, sistemde kalan tek etkin yönetici mi?"""
        admins = [u["id"] for u in self.db.get_all_users()
                  if u.get("role") == "admin" and u.get("is_active", 1)]
        return admins == [user_id]

    def update_user(self, user_id, **kwargs):
        if kwargs.get("role", "admin") not in PermissionManager.ROLES:
            return False
        loses_admin = kwargs.get("role", "admin") != "admin" or not kwargs.get("is_active", 1)
        if loses_admin and self.is_last_admin(user_id):
            logger.warning(LAST_ADMIN_ERROR)
            return False
        return self.db.update_user(user_id, **kwargs)

    def change_password(self, user_id, old_password, new_password):
        users = self.db.get_all_users()
        target = next((u for u in users if u["id"] == user_id), None)
        if not target:
            return False, "Kullanici bulunamadi."
        if not verify_password(old_password, target["password_hash"]):
            return False, "Mevcut sifre yanlis."
        pw_error = validate_password_policy(new_password)
        if pw_error:
            return False, pw_error
        new_hash = hash_password(new_password)
        ok = self.db.update_user(user_id, password_hash=new_hash, must_change_password=0)
        if ok:
            self.db.delete_user_remember_tokens(user_id)
        return ok, None

    def admin_reset_password(self, user_id, new_password):
        pw_error = validate_password_policy(new_password)
        if pw_error:
            return False, pw_error
        new_hash = hash_password(new_password)
        ok = self.db.update_user(user_id, password_hash=new_hash, must_change_password=1)
        if ok:
            self.db.delete_user_remember_tokens(user_id)
        return ok, (None if ok else "Şifre sıfırlanamadı.")

    def delete_user(self, user_id):
        if self.is_last_admin(user_id):
            logger.warning(LAST_ADMIN_ERROR)
            return False
        return self.db.delete_user(user_id)

    def toggle_user_active(self, user_id):
        users = self.db.get_all_users()
        target = next((u for u in users if u["id"] == user_id), None)
        if not target:
            return False
        new_state = 0 if target.get("is_active", 1) else 1
        return self.update_user(user_id, is_active=new_state)

    def set_security_question(self, user_id: int, question: str, answer: str) -> tuple[bool, str | None]:
        """Kullanıcı için güvenlik sorusu ve hashlenmiş cevabı kaydeder."""
        question = (question or "").strip()
        if not question:
            return False, "Güvenlik sorusu boş olamaz."
        clean_ans = normalize_security_answer(answer)
        if len(clean_ans) < 2:
            return False, "Güvenlik sorusu cevabı en az 2 karakter olmalıdır."
        
        ans_hash = hash_password(clean_ans)
        ok = self.db.update_user(
            user_id,
            security_question=question,
            security_answer_hash=ans_hash
        )
        if ok:
            logger.info(f"Kullanıcı id {user_id} için güvenlik sorusu güncellendi.")
            return True, None
        return False, "Güvenlik sorusu kaydedilemedi."

    def get_security_question(self, username: str) -> tuple[str | None, str | None]:
        """Kullanıcı adından güvenlik sorusunu getirir."""
        clean_user = str(username or "").strip()
        if not clean_user:
            return None, "Kullanıcı adı belirtilmedi."
        user_dict = self.db.get_user_by_username(clean_user)
        if not user_dict:
            return None, "Kullanıcı bulunamadı."
        q = user_dict.get("security_question", "")
        has_ans = bool(user_dict.get("security_answer_hash"))
        if not q or not has_ans:
            return None, "Bu kullanıcı için tanımlı bir güvenlik sorusu bulunmuyor."
        return q, None

    def verify_security_question_and_reset(
        self, username: str, answer: str, new_password: str
    ) -> tuple[bool, str | None]:
        """Güvenlik sorusu cevabını doğrulayıp yeni şifreyi tanımlar."""
        clean_user = str(username or "").strip()
        if not clean_user:
            return False, "Kullanıcı adı belirtilmedi."
        locked, lock_msg = check_lockout(clean_user)
        if locked:
            return False, f"Çok fazla hatalı deneme. {lock_msg}"

        user_dict = self.db.get_user_by_username(clean_user)
        if not user_dict:
            verify_password(normalize_security_answer(answer), _DUMMY_HASH)
            record_attempt(success=False, username=clean_user)
            return False, "Kullanıcı bulunamadı."
        if not user_dict.get("is_active", 1):
            verify_password(normalize_security_answer(answer), _DUMMY_HASH)
            return False, "Hesap pasif durumda. Sistem yöneticinize başvurun."
        
        stored_hash = user_dict.get("security_answer_hash", "")
        if not stored_hash:
            verify_password(normalize_security_answer(answer), _DUMMY_HASH)
            return False, "Bu hesap için tanımlı güvenlik sorusu cevabı bulunmuyor."

        if not verify_password(normalize_security_answer(answer), stored_hash):
            just_locked, msg = record_attempt(success=False, username=clean_user)
            if just_locked:
                return False, f"Çok fazla hatalı deneme. {msg}"
            return False, "Güvenlik sorusu cevabı hatalı."

        pw_error = validate_password_policy(new_password)
        if pw_error:
            return False, pw_error

        new_hash = hash_password(new_password)
        ok = self.db.update_user(user_dict["id"], password_hash=new_hash, must_change_password=0)
        if ok:
            self.db.delete_user_remember_tokens(user_dict["id"])
            record_attempt(success=True, username=clean_user)
            logger.info(f"Kullanıcı '{clean_user}' güvenlik sorusu ile şifresini başarıyla sıfırladı.")
            return True, None
        return False, "Şifre güncellenemedi."

    def generate_and_save_recovery_key(self, user_id: int) -> tuple[str | None, str | None]:
        """16 haneli yeni bir acil durum kurtarma anahtarı üretir, hash'ler ve kaydeder."""
        raw_key = generate_recovery_key()
        normalized_key = normalize_recovery_key(raw_key)
        key_hash = hash_password(normalized_key)
        ok = self.db.update_user(user_id, recovery_key_hash=key_hash)
        if ok:
            logger.info(f"Kullanıcı id {user_id} için yeni kurtarma anahtarı üretildi.")
            return raw_key, None
        return None, "Kurtarma anahtarı kaydedilemedi."

    def verify_recovery_key_and_reset(
        self, username: str, recovery_key: str, new_password: str
    ) -> tuple[bool, str | None]:
        """Acil durum kurtarma anahtarı ile şifreyi sıfırlar.

        Anahtar tek kullanımlıktır: başarılı kullanımdan sonra geçersizleştirilir ve
        yerine yeni bir kurtarma anahtarı üretilir (mesajla döndürülür).
        """
        clean_user = str(username or "").strip()
        if not clean_user:
            return False, "Kullanıcı adı belirtilmedi."
        locked, lock_msg = check_lockout(clean_user)
        if locked:
            return False, f"Çok fazla hatalı deneme. {lock_msg}"

        user_dict = self.db.get_user_by_username(clean_user)
        if not user_dict:
            verify_password(normalize_recovery_key(recovery_key), _DUMMY_HASH)
            record_attempt(success=False, username=clean_user)
            return False, "Kullanıcı bulunamadı."
        if not user_dict.get("is_active", 1):
            verify_password(normalize_recovery_key(recovery_key), _DUMMY_HASH)
            return False, "Hesap pasif durumda."

        stored_hash = user_dict.get("recovery_key_hash", "")
        if not stored_hash:
            verify_password(normalize_recovery_key(recovery_key), _DUMMY_HASH)
            return False, "Bu hesap için tanımlı bir kurtarma anahtarı bulunmuyor."

        if not verify_password(normalize_recovery_key(recovery_key), stored_hash):
            just_locked, msg = record_attempt(success=False, username=clean_user)
            if just_locked:
                return False, f"Çok fazla hatalı deneme. {msg}"
            return False, "Geçersiz kurtarma anahtarı."
            return False, "Geçersiz kurtarma anahtarı."

        pw_error = validate_password_policy(new_password)
        if pw_error:
            return False, pw_error

        new_hash = hash_password(new_password)
        ok = self.db.update_user(user_dict["id"], password_hash=new_hash, must_change_password=0)
        if ok:
            self.db.delete_user_remember_tokens(user_dict["id"])
            # Tek kullanimlik: anahtari gecersizlestir ve yenisini uret
            new_key, key_err = self.generate_and_save_recovery_key(user_dict["id"])
            record_attempt(success=True, username=username)
            logger.info(f"Kullanıcı '{username}' kurtarma anahtarı ile şifresini sıfırladı; anahtar yenilendi.")
            if key_err or not new_key:
                return True, "Kurtarma anahtarı kullanıldı ve geçersiz kılındı. Yeni anahtar üretilemedi; yöneticinize başvurun."
            return True, (
                "Kurtarma anahtarı kullanıldı ve geçersiz kılındı.\n"
                f"Yeni kurtarma anahtarınız: {new_key}\n"
                "Bunu güvenli bir yere kaydedin."
            )
        return False, "Şifre güncellenemedi."

    def cli_emergency_reset_admin(self, custom_password: str = None) -> tuple[bool, str, str]:
        """CLI acil durum aracı: Admin şifresini sıfırlar, yeni kurtarma anahtarı üretir."""
        admin_dict = self.db.get_user_by_username("admin")
        pw = custom_password or generate_initial_admin_password()
        pw_hash = hash_password(pw)
        
        if not admin_dict:
            self.db.create_default_admin(pw_hash)
            admin_dict = self.db.get_user_by_username("admin")

        admin_id = admin_dict["id"]
        raw_key, _ = self.generate_and_save_recovery_key(admin_id)
        self.db.update_user(admin_id, password_hash=pw_hash, is_active=1, must_change_password=1)
        self.db.delete_user_remember_tokens(admin_id)
        reset_lockout_state()
        logger.info("CLI Acil Durum: Admin şifresi ve kurtarma anahtarı başarıyla sıfırlandı.")
        return True, pw, (raw_key or "")
