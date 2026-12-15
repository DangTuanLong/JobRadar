"""Canonical skill catalog and manifest dependency patterns for GitHub provenance."""

from __future__ import annotations

import re

from app.schemas.profile import SkillCategory

CANONICAL_SKILLS: dict[str, tuple[str, SkillCategory]] = {
    # Languages
    "python": ("Python", "language"), "py": ("Python", "language"),
    "kotlin": ("Kotlin", "language"), "java": ("Java", "language"),
    "javascript": ("JavaScript", "language"), "js": ("JavaScript", "language"),
    "typescript": ("TypeScript", "language"), "ts": ("TypeScript", "language"),
    "dart": ("Dart", "language"), "go": ("Go", "language"), "golang": ("Go", "language"),
    "rust": ("Rust", "language"), "c++": ("C++", "language"), "cpp": ("C++", "language"),
    "c#": ("C#", "language"), "csharp": ("C#", "language"), "swift": ("Swift", "language"),
    "sql": ("SQL", "database"),
    # Mobile / Android / Kotlin ecosystem
    "android": ("Android", "framework"), "flutter": ("Flutter", "framework"),
    "jetpack compose": ("Jetpack Compose", "framework"),
    "compose": ("Jetpack Compose", "framework"),
    "coroutines": ("Coroutines", "framework"),
    "hilt": ("Hilt", "framework"), "dagger": ("Dagger", "framework"),
    "koin": ("Koin", "framework"),
    "ktor": ("Ktor", "framework"), "ktor client": ("Ktor", "framework"),
    "ktor server": ("Ktor", "framework"),
    "retrofit": ("Retrofit", "framework"),
    "coil": ("Coil", "framework"), "coil 3": ("Coil", "framework"),
    "room": ("Room", "database"), "room database": ("Room", "database"),
    "exposed": ("Exposed ORM", "database"), "exposed orm": ("Exposed ORM", "database"),
    "hikaricp": ("HikariCP", "database"), "netty": ("Netty", "framework"),
    "firebase": ("Firebase", "cloud_devops"), "firestore": ("Firebase", "cloud_devops"),
    "fcm": ("Firebase", "cloud_devops"),
    "livekit": ("LiveKit", "framework"), "livekit sdk": ("LiveKit", "framework"),
    "workmanager": ("WorkManager", "framework"),
    "mvvm": ("MVVM", "other"), "mvi": ("MVI", "other"),
    "clean architecture": ("Clean Architecture", "other"),
    "gradle": ("Gradle", "tool"), "junit": ("JUnit", "tool"), "mockk": ("MockK", "tool"),
    # Backend & Web frameworks
    "fastapi": ("FastAPI", "framework"), "django": ("Django", "framework"),
    "flask": ("Flask", "framework"), "spring boot": ("Spring Boot", "framework"),
    "springboot": ("Spring Boot", "framework"), "graphql": ("GraphQL", "framework"),
    "grpc": ("gRPC", "framework"), "websocket": ("WebSocket", "framework"),
    "react": ("React", "framework"), "reactjs": ("React", "framework"),
    "next.js": ("Next.js", "framework"), "nextjs": ("Next.js", "framework"),
    "node.js": ("Node.js", "framework"), "nodejs": ("Node.js", "framework"),
    "nestjs": ("NestJS", "framework"), "express": ("Express.js", "framework"),
    "vue": ("Vue.js", "framework"), "angular": ("Angular", "framework"),
    "tailwind css": ("Tailwind CSS", "framework"), "tailwindcss": ("Tailwind CSS", "framework"),
    "sqlalchemy": ("SQLAlchemy", "database"), "prisma": ("Prisma", "database"),
    "pydantic": ("Pydantic", "framework"),
    # Databases & Messaging
    "postgresql": ("PostgreSQL", "database"), "postgres": ("PostgreSQL", "database"),
    "mysql": ("MySQL", "database"), "sqlite": ("SQLite", "database"),
    "supabase": ("Supabase", "database"), "mongodb": ("MongoDB", "database"),
    "redis": ("Redis", "database"), "elasticsearch": ("Elasticsearch", "database"),
    "kafka": ("Kafka", "cloud_devops"), "rabbitmq": ("RabbitMQ", "cloud_devops"),
    # Cloud, DevOps & AI
    "docker": ("Docker", "cloud_devops"), "kubernetes": ("Kubernetes", "cloud_devops"),
    "k8s": ("Kubernetes", "cloud_devops"), "terraform": ("Terraform", "cloud_devops"),
    "github actions": ("GitHub Actions", "cloud_devops"), "ci/cd": ("CI/CD", "cloud_devops"),
    "cloudflare r2": ("Cloudflare R2", "cloud_devops"),
    "aws": ("AWS", "cloud_devops"), "gcp": ("GCP", "cloud_devops"),
    "nginx": ("Nginx", "cloud_devops"),
    "render": ("Render", "cloud_devops"),
    "gemini api": ("Gemini API", "ai_ml"),
    "langchain": ("LangChain", "ai_ml"), "langgraph": ("LangGraph", "ai_ml"),
    "pytorch": ("PyTorch", "ai_ml"), "tensorflow": ("TensorFlow", "ai_ml"),
    "tf": ("TensorFlow", "ai_ml"),
    "git": ("Git", "tool"),
}  # fmt: skip

# Keys matched ONLY via structured path/manifest/explicit signals (not noisy bare words in prose).
PROSE_EXCLUDED_ALIASES: frozenset[str] = frozenset({"render"})

# Explicit prose patterns for ambiguous names like "Render" (e.g., "Docker / Render").
EXPLICIT_PROSE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "render",
        re.compile(
            r"(?:docker\s*/\s*render|render\.com|render\.yaml|deploy(?:ed)?\s+on\s+render)",
            re.IGNORECASE,
        ),
    ),
)

# Dependency artifact regexes matched inside build.gradle(.kts), libs.versions.toml,
# pyproject.toml, requirements.txt, package.json, pubspec.yaml, pom.xml, go.mod, Cargo.toml.
MANIFEST_DEPENDENCY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("jetpack compose", re.compile(r"androidx\.compose|compose-bom|jetpack\.compose", re.I)),
    ("room", re.compile(r"androidx\.room|room-runtime|room-ktx|room-compiler", re.I)),
    ("hilt", re.compile(r"com\.google\.dagger[:.]hilt|hilt-android", re.I)),
    ("koin", re.compile(r"io\.insert-koin|koin-android|koin-ktor|koin-core", re.I)),
    ("ktor", re.compile(r"io\.ktor|ktor-server|ktor-client", re.I)),
    ("retrofit", re.compile(r"com\.squareup\.retrofit2|retrofit", re.I)),
    ("coil", re.compile(r"io\.coil-kt|coil-compose", re.I)),
    ("coroutines", re.compile(r"kotlinx-coroutines", re.I)),
    (
        "firebase",
        re.compile(
            r"com\.google\.firebase|firebase-(?:auth|firestore|messaging|bom)",
            re.I,
        ),
    ),
    ("livekit", re.compile(r"io\.livekit|livekit-android|livekit-client", re.I)),
    ("exposed orm", re.compile(r"org\.jetbrains\.exposed|exposed-core|exposed-dao", re.I)),
    ("hikaricp", re.compile(r"com\.zaxxer|hikaricp", re.I)),
    ("netty", re.compile(r"ktor-server-netty|io\.netty", re.I)),
    ("postgresql", re.compile(r"org\.postgresql|psycopg|asyncpg|pgvector", re.I)),
    ("supabase", re.compile(r"supabase", re.I)),
    ("gemini api", re.compile(r"google-genai|generativeai|@google/genai", re.I)),
    ("cloudflare r2", re.compile(r"cloudflare\.r2|r2_bucket|r2_endpoint", re.I)),
    ("fastapi", re.compile(r"\bfastapi\b", re.I)),
    ("django", re.compile(r"\bdjango\b", re.I)),
    ("spring boot", re.compile(r"spring-boot-starter|org\.springframework\.boot", re.I)),
    ("langchain", re.compile(r"\blangchain\b", re.I)),
    ("langgraph", re.compile(r"\blanggraph\b", re.I)),
    ("pytorch", re.compile(r"\btorch\b|\bpytorch\b", re.I)),
    ("react", re.compile(r"\"react\"\s*:|react-dom", re.I)),
    ("next.js", re.compile(r"\"next\"\s*:", re.I)),
    ("tailwind css", re.compile(r"tailwindcss", re.I)),
    ("redis", re.compile(r"\bredis\b|ioredis|lettuce-core", re.I)),
    ("mongodb", re.compile(r"pymongo|mongoose|mongodb", re.I)),
    ("docker", re.compile(r"^\s*FROM\s+\S+|docker-compose", re.I | re.M)),
    ("github actions", re.compile(r"^\s*runs-on\s*:|actions/checkout", re.I | re.M)),
    ("junit", re.compile(r"junit-jupiter|junit:junit|org\.junit", re.I)),
    ("mockk", re.compile(r"io\.mockk|mockk", re.I)),
    ("workmanager", re.compile(r"androidx\.work|work-runtime", re.I)),
)


def scan_manifest_dependencies(
    manifest_text: str,
) -> list[tuple[str, str, SkillCategory]]:
    """Detect canonical skills from real dependency/config files."""
    if not manifest_text:
        return []
    found: list[tuple[str, str, SkillCategory]] = []
    seen: set[str] = set()
    for skill_key, pattern in MANIFEST_DEPENDENCY_PATTERNS:
        if skill_key in seen or not pattern.search(manifest_text):
            continue
        if skill_key in CANONICAL_SKILLS:
            display, category = CANONICAL_SKILLS[skill_key]
            seen.add(skill_key)
            found.append((display.lower(), display, category))
    return found
