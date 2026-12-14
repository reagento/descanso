.. _authorization:

Authorization
===========================

This section covers different approaches to add authentication to your API requests.

Static auth data
----------------------------

For static credentials stored in your client instance, use a transformer with a format string that references the client (``self``).
The format string is evaluated when the request is built, not when the client instance is created.

.. code-block:: python

    from requests import Session

    from descanso.http.requests import RequestsClient
    from descanso.transformers.request import Header

    class ApiClient(RequestsClient):
        def __init__(self, base_url: str, session: Session, token: str) -> None:
            super().__init__(
                base_url=base_url,
                session=session,
                transformers=[
                    Header("Authorization", "Bearer {self.token}")
                ]
            )
            self.token = token

Dynamic auth data
----------------------------

For dynamic credentials that require custom retrieval logic (e.g., token refresh or rotation),
override the ``send_request`` or ``asend_request`` method and implement your authentication logic there.

.. code-block:: python

    from contextlib import AbstractContextManager

    from descanso.client import SyncResponseWrapper
    from descanso.http.requests import RequestsClient
    from descanso.request import HttpRequest

    class ApiClient(RequestsClient):
        def send_request(
            self,
            request: HttpRequest,
        ) -> AbstractContextManager[SyncResponseWrapper]:
            token = self._get_fresh_token()  # custom logic
            request.headers["Authorization"] = f"Bearer {token}"
            return super().send_request(request)

        def _get_fresh_token(self) -> str:
            # Implement token refresh or retrieval logic here
            ...

Basic authentication
----------------------------

For HTTP Basic authentication, use the :class:`~descanso.transformers.request.BasicAuth` transformer
to automatically encode credentials and add the ``Authorization`` header.

Use the ``from_credentials`` classmethod for constant username and password values.
For dynamic credentials, provide format string templates or callable templates that extract values from method arguments.

.. code-block:: python

    from requests import Session

    from descanso import RestBuilder
    from descanso.http.requests import RequestsClient
    from descanso.transformers.request import BasicAuth

    rest = RestBuilder()

    class Client(RequestsClient):
        def __init__(self, base_url: str, session: Session) -> None:
            super().__init__(
                base_url=base_url,
                session=session,
                transformers=[
                    BasicAuth.from_credentials("admin", "password")
                ]
            )

        @rest.post(
            "/login",
            BasicAuth("{user}", "{password}"),
        )
        def login(self, user: str, password: str):
            ...
