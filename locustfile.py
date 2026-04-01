import base64
from locust import HttpUser, task, between


class GatewayUser(HttpUser):
    # Имитируем задержку
    wait_time = between(0.5, 1.0)

    @task
    def send_audio(self):
        raw_data = b"x" * 15000  # 15 KB сырых данных
        b64_payload = base64.b64encode(raw_data).decode("utf-8")

        request_data = {
            "agent_id": "locust-agent",
            "payload": b64_payload
        }

        # POST-запрос
        with self.client.post(
            "/process",
            json=request_data,
            catch_response=True
        ) as response:
            if response.status_code == 200:
                response.success()
            elif response.status_code == 503:
                # Если сработал предохранитель по памяти
                response.failure("503: Memory Circuit Breaker Triggered")
            else:
                response.failure(
                    f"Unexpected status: {response.status_code}"
                )
