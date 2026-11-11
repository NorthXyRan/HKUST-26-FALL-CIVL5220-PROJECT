import os
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, unquote

def download_mic_pdfs():
    # Define the target URLs and their corresponding file prefixes
    sources = {
        "steel": "https://www.bd.gov.hk/en/resources/codes-and-references/modular-integrated-construction/mic_steelList.html",
        "concrete": "https://www.bd.gov.hk/en/resources/codes-and-references/modular-integrated-construction/mic_concreteList.html"
    }
    
    output_dir = "datasets/mic/raw_pdfs"

    # Create the target directory if it doesn't exist
    os.makedirs(output_dir, exist_ok=True)
    print(f"Created/verified directory: {output_dir}")

    # Process each website
    for prefix, url in sources.items():
        print(f"\nScanning {prefix} site...")
        try:
            # Fetch the webpage content
            response = requests.get(url)
            response.raise_for_status()
        except requests.RequestException as e:
            print(f"Failed to access {url}: {e}")
            continue

        # Parse the HTML to find links
        soup = BeautifulSoup(response.text, 'html.parser')
        
        # Find all <a> tags with an href attribute ending in .pdf
        links = soup.find_all('a', href=True)
        pdf_links = [a for a in links if a['href'].lower().endswith('.pdf')]
        
        print(f"Found {len(pdf_links)} total PDF link(s) for {prefix}.")

        download_count = 0
        # Download each PDF if it matches the criteria
        for link in pdf_links:
            raw_href = link['href']
            
            # Convert relative URLs to absolute URLs
            absolute_url = urljoin(url, raw_href)
            
            # Extract the original filename and decode URL encoding (e.g. %20 to space)
            original_filename = unquote(absolute_url.split('/')[-1])
            
            # Separate the name and the extension
            name_without_ext, ext = os.path.splitext(original_filename)
            
            # Check if the filename ends with _GL
            if not name_without_ext.endswith('_GL'):
                continue
                
            download_count += 1
            
            # Construct the new filename with the requested prefix
            new_filename = f"{prefix}_{original_filename}"
            filepath = os.path.join(output_dir, new_filename)
            
            print(f"Downloading: {new_filename}")
            
            try:
                # Stream the download to handle larger files efficiently
                pdf_response = requests.get(absolute_url, stream=True)
                pdf_response.raise_for_status()
                
                with open(filepath, 'wb') as f:
                    for chunk in pdf_response.iter_content(chunk_size=8192):
                        f.write(chunk)
            except requests.RequestException as e:
                print(f"Failed to download {absolute_url}: {e}")
                
        print(f"Successfully downloaded {download_count} '_GL' PDF(s) for {prefix}.")

    print("\nDownload process completed.")

if __name__ == "__main__":
    download_mic_pdfs()