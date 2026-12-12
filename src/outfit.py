import torch
import torch.nn as nn
from transformers import CLIPProcessor, CLIPModel
from PIL import Image
import os

# Define the exact MLP architecture you used in Colab
class CompatibilityMLP(nn.Module):
    def __init__(self, embedding_dim=512):
        super().__init__()
        self.fc1 = nn.Linear(embedding_dim * 2, 512)
        self.fc2 = nn.Linear(512, 128)
        self.fc3 = nn.Linear(128, 1)
        self.relu = nn.ReLU()
        self.sigmoid = nn.Sigmoid()
        
    def forward(self, item_a, item_b):
        x = torch.cat([item_a, item_b], dim=1)
        x = self.relu(self.fc1(x))
        x = self.relu(self.fc2(x))
        return self.sigmoid(self.fc3(x))

# Global variables to load models only once
_clip_model = None
_clip_processor = None
_mlp_model = None

def _load_models():
    global _clip_model, _clip_processor, _mlp_model
    
    if _clip_model is None:
        print("Loading FashionCLIP and MLP...")
        # 1. Load FashionCLIP
        _clip_model = CLIPModel.from_pretrained("patrickjohncyh/fashion-clip")
        _clip_processor = CLIPProcessor.from_pretrained("patrickjohncyh/fashion-clip")
        
        # 2. Load your trained MLP
        BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        MLP_PATH = os.path.join(BASE, "models", "mlp_compatibility.pth")
        
        _mlp_model = CompatibilityMLP()
        _mlp_model.load_state_dict(torch.load(MLP_PATH, map_location='cpu'))
        _mlp_model.eval()

def get_embedding(image_path):
    """Converts an image into a 512-number vector using FashionCLIP."""
    _load_models()
    try:
        image = Image.open(image_path).convert("RGB")
        inputs = _clip_processor(images=image, return_tensors="pt")
        with torch.no_grad():
            out = _clip_model.get_image_features(**inputs)
            if hasattr(out, 'image_embeds'):
                embs = out.image_embeds
            elif hasattr(out, 'pooler_output'):
                embs = out.pooler_output
            else:
                embs = out
            
            embs = embs / embs.norm(p=2, dim=-1, keepdim=True)
            return embs.squeeze(0)
    except Exception as e:
        print(f"Error processing image {image_path}: {e}")
        return None

def score_compatibility(image_path_a, image_path_b):
    """Takes two image paths and returns a compatibility score between 0 and 1."""
    _load_models()
    
    emb_a = get_embedding(image_path_a)
    emb_b = get_embedding(image_path_b)
    
    if emb_a is None or emb_b is None:
        return 0.0
        
    with torch.no_grad():
        score = _mlp_model(emb_a.unsqueeze(0), emb_b.unsqueeze(0)).item()
    return score