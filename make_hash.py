import streamlit_authenticator as stauth

passwords = ["rhehahf34@"]

from streamlit_authenticator.utilities.hasher import Hasher

hashed_list = Hasher.hash_list(passwords)
print(hashed_list)
