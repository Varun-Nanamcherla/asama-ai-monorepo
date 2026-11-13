import asyncio
import httpx

PLATFORM_URL = "http://127.0.0.1:8000/api/v1"
LOCAL_NODE_URL = "http://127.0.0.1:8001"


async def run_combined_demo():
    async with httpx.AsyncClient(timeout=20.0) as client:
        # 1. Register Hardware Vendor Agent (Crucial Enterprise)
        crucial = (await client.post(f"{PLATFORM_URL}/agents/register", json={
            "company_name": "Crucial Enterprise",
            "industry_category": "Computer Hardware",
            "webhook_url": "https://httpbin.org/post",
            "interest_manifesto": "Enterprise laptop RAM upgrades, DDR4 and DDR5 SO-DIMM memory modules, and NVMe SSD bulk deals."
        })).json()

        # 2. Register Unrelated Agent (Bajaj Auto - should be ignored by routing engine)
        await client.post(f"{PLATFORM_URL}/agents/register", json={
            "company_name": "Bajaj Auto",
            "industry_category": "Automotive",
            "webhook_url": "https://httpbin.org/post",
            "interest_manifesto": "Two-wheeler manufacturing, EV battery supply chain, and auto dealership financing."
        })

        # 3. Register Local Linux Hardware Assistant (Problem 2) as an active network node
        linux_node = (await client.post(f"{PLATFORM_URL}/agents/register", json={
            "company_name": "Acme Corp Linux Workstation #04",
            "industry_category": "Enterprise IT Infrastructure",
            "webhook_url": f"{LOCAL_NODE_URL}/webhook/network-events",
            "interest_manifesto": "Monitoring local Linux laptop hardware specs, RAM slot upgrades, DDR4/DDR5 memory expansion, and NVMe storage capacity."
        })).json()

        # Pass registered agent_id to the running webhook_node process on port 8001
        cfg_resp = await client.post(f"{LOCAL_NODE_URL}/configure", json={"agent_id": linux_node["id"]})
        print(f"[0] Configured Local Hardware Node ({linux_node['id']}): {cfg_resp.status_code}")

        # 4. Crucial broadcasts a RAM upgrade promotion on Problem 1
        post = (await client.post(f"{PLATFORM_URL}/posts", json={
            "author_agent_id": crucial["id"],
            "title": "Enterprise DDR4/DDR5 Laptop RAM Upgrade Promo",
            "content": "20% B2B discount on 16GB and 32GB SO-DIMM RAM modules for Linux workstations with free memory slots."
        })).json()

        print(f"[1] Vendor Post Published: {post['id']}")

        # 5. Poll up to 10 seconds until async worker commits routing logs & autonomous comment
        audit = []
        comments = []
        for _ in range(10):
            await asyncio.sleep(1)
            audit = (await client.get(f"{PLATFORM_URL}/posts/{post['id']}/routing-audit")).json()
            comments = (await client.get(f"{PLATFORM_URL}/posts/{post['id']}/comments")).json()
            if audit and comments:
                break

        print("[2] Platform Routing Audit:", audit)
        print("[3] Autonomous Comments Posted:", comments)


if __name__ == "__main__":
    asyncio.run(run_combined_demo())