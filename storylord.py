import base64
import logging
import os
import textwrap
import time
import uuid

from PIL import Image, ImageDraw, ImageFont
from openai import OpenAI

STYLE_PREFIX = "Children's book illustration, watercolor style: "
MAX_RETRIES = 3


class StoryLord:

    def __init__(self, logger_name="storylord", openai_api_key=None):
        self.logger = logging.getLogger(logger_name)
        self.logger.setLevel(logging.DEBUG)
        handler = logging.StreamHandler()
        self.logger.addHandler(handler)
        self.client = OpenAI(api_key=openai_api_key)

    def _chat(self, messages):
        delay = 2
        for attempt in range(MAX_RETRIES):
            try:
                response = self.client.chat.completions.create(
                    model="gpt-4o-mini",
                    messages=messages,
                )
                return response.choices[0].message.content
            except Exception as e:
                if attempt == MAX_RETRIES - 1:
                    raise RuntimeError(f"Chat API failed after {MAX_RETRIES} attempts: {e}") from e
                self.logger.warning(f"Chat API error (attempt {attempt + 1}): {e}; retrying in {delay}s")
                time.sleep(delay)
                delay *= 2

    def _generate_image(self, prompt):
        delay = 2
        for attempt in range(MAX_RETRIES):
            try:
                response = self.client.images.generate(
                    model="dall-e-3",
                    prompt=STYLE_PREFIX + prompt,
                    n=1,
                    size="1024x1024",
                    style="vivid",
                    response_format="b64_json",
                )
                return base64.b64decode(response.data[0].b64_json)
            except Exception as e:
                if attempt == MAX_RETRIES - 1:
                    raise RuntimeError(f"Image API failed after {MAX_RETRIES} attempts: {e}") from e
                self.logger.warning(f"Image API error (attempt {attempt + 1}): {e}; retrying in {delay}s")
                time.sleep(delay)
                delay *= 2

    def create_story(self, story_prompt, artifact_directory):
        if not os.path.exists(f"{artifact_directory}/story.txt"):
            self.logger.info("Generating story")
            story_text = self._chat([
                {"role": "system", "content": (
                    "You are a children's book author. Write short, simple, age-appropriate stories "
                    "with vivid imagery, engaging characters, and a clear moral. Keep each paragraph "
                    "to 2-3 sentences so they fit nicely on a single illustrated page."
                )},
                {"role": "user", "content": f"Write me a story about the following: {story_prompt}"},
            ])
            with open(f"{artifact_directory}/story.txt", "w") as f:
                f.write(story_text)
        else:
            self.logger.info("Story exists; skipping generation")
            with open(f"{artifact_directory}/story.txt", "r") as f:
                story_text = f.read()

        return story_text

    def create_image_captions(self, pages, artifact_directory):
        image_captions = []
        for i, page in enumerate(pages):
            filename = f"caption_{i:02d}.txt"
            if not os.path.exists(f"{artifact_directory}/{filename}"):
                self.logger.info(f"Generating caption {i:02d}")
                caption = self._chat([
                    {"role": "system", "content": (
                        "You are an illustrator's assistant for a children's book. "
                        "Write a single concise, visually descriptive sentence that captures "
                        "the key scene for an illustrator to paint."
                    )},
                    {"role": "user", "content": f'Write a single sentence image caption for this text: "{page}"'},
                ])
                with open(f"{artifact_directory}/{filename}", "w") as f:
                    f.write(caption)
            else:
                self.logger.info(f"Caption {i:02d} exists; skipping generation")
                with open(f"{artifact_directory}/{filename}", "r") as f:
                    caption = f.read()

            image_captions.append(caption)

        return image_captions

    def create_images(self, image_captions, artifact_directory):
        for i, caption in enumerate(image_captions):
            filename = f"img_{i:02d}.png"
            if not os.path.exists(f"{artifact_directory}/{filename}"):
                self.logger.info(f"Generating image {i:02d}")
                image_data = self._generate_image(caption)
                with open(f"{artifact_directory}/{filename}", "wb") as f:
                    f.write(image_data)
            else:
                self.logger.info(f"Image {i:02d} exists; skipping generation")

    def _load_font(self, size=40):
        try:
            return ImageFont.truetype("Verdana", size=size)
        except (IOError, OSError):
            self.logger.warning("Verdana font not found; falling back to default font")
            return ImageFont.load_default()

    def create_pdf(self, pages, artifact_directory):
        image_files = sorted(
            f for f in os.listdir(artifact_directory)
            if f.startswith("img_") and f.endswith(".png")
        )

        if not image_files:
            raise RuntimeError("No images found to assemble into PDF")

        font = self._load_font()
        image_list = []
        for page_text, image_file in zip(pages, image_files):
            image = Image.open(os.path.join(artifact_directory, image_file))
            canvas = Image.new("RGB", (1024, 1500), (255, 255, 255))
            canvas.paste(image, (0, 0))

            draw = ImageDraw.Draw(canvas)
            draw.text(
                (30, 1024 + 30),
                "\n".join(textwrap.wrap(page_text, width=45)),
                fill=(0, 0, 0),
                font=font,
            )
            image_list.append(canvas)

        first = image_list.pop(0)
        first.save(f"{artifact_directory}/storybook.pdf", save_all=True, append_images=image_list)

    def create_storybook(self, story_prompt, artifact_directory=None):
        if artifact_directory is None:
            artifact_directory = f"./tmp/{str(uuid.uuid4())}"
            os.makedirs(artifact_directory, exist_ok=True)

        story_text = self.create_story(story_prompt, artifact_directory)
        pages = [p for p in story_text.split("\n") if p]
        image_captions = self.create_image_captions(pages, artifact_directory)
        self.create_images(image_captions, artifact_directory)
        self.create_pdf(pages, artifact_directory)
